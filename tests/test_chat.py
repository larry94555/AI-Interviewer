"""The chat over the WebSocket of the real server, with a stand-in for Claude."""

import json
import socket
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fake_model import FakeModelClient, FakeModelSession, fake_app
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from websockets.sync.client import connect

from interviewer.chat import STARTS_OVER
from interviewer.config import load_config
from interviewer.logs import setup_logging
from interviewer.model import ModelError, Reply
from interviewer.server import HOST

URL = f"http://{HOST}:8760"
WS = f"ws://{HOST}:8760/ws"
END = {"type": "end"}


def client_for(claude: FakeModelClient) -> TestClient:
    setup_logging(load_config().settings)
    return TestClient(fake_app(claude), base_url=URL, headers={"origin": URL})


def text(words: str) -> dict[str, str]:
    return {"type": "text", "text": words}


def say(websocket: WebSocketTestSession, words: str) -> list[dict[str, Any]]:
    """All that the server sends until the answer is over."""
    websocket.send_json(text(words))
    answer = [websocket.receive_json()]
    while answer[-1]["type"] == "text":
        answer.append(websocket.receive_json())
    return answer


def answers_logged(data_dir: Path) -> list[dict[str, Any]]:
    lines = (data_dir / "logs" / "interviewer.log").read_text("utf-8").splitlines()
    return [entry for entry in map(json.loads, lines) if entry["event"] == "chat.answer"]


def test_answers_are_streamed_in_one_conversation(tmp_path: Path) -> None:
    claude = FakeModelClient({"interviewer": [["Private ", "words"], ["More"]]})
    with client_for(claude).websocket_connect(WS) as websocket:
        websocket.receive_json()
        assert claude.system_prompts == []  # nothing is started before the first message
        assert say(websocket, "Secret one") == [text("Private "), text("words"), END]
        assert say(websocket, "Secret two") == [text("More"), END]
    assert claude.prompts == [("interviewer", "Secret one"), ("interviewer", "Secret two")]
    assert len(claude.system_prompts) == 1
    entries = answers_logged(tmp_path / "ai-interviewer-data")
    assert [entry["error"] for entry in entries] == [None, None]
    assert "Private" not in str(entries) and "Secret" not in str(entries)


def test_each_connection_is_a_conversation_and_a_run_of_its_own() -> None:
    Path("models.toml").write_text("[caps.run]\nall = 1\n", "utf-8")
    claude = FakeModelClient({"interviewer": [["One"], ["Two"]]})
    page = client_for(claude)
    with page.websocket_connect(WS) as first, page.websocket_connect(WS) as second:
        first.receive_json()
        second.receive_json()
        assert say(first, "a") == [text("One"), END]
        [stopped] = say(first, "b")
        assert stopped["type"] == "error"
        assert "the cap of 1 per run for all models together is reached" in stopped["message"]
        assert say(second, "c") == [text("Two"), END]
    assert claude.prompts == [("interviewer", "a"), ("interviewer", "c")]
    assert len(claude.system_prompts) == 2


def test_after_a_failed_answer_the_conversation_starts_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude = FakeModelClient({"interviewer": [["Half ", "whole"], ["Again"]]})
    send = FakeModelSession.send

    async def fail(self: FakeModelSession, prompt: str) -> AsyncIterator[str | Reply]:
        async for item in send(self, prompt):
            yield item
            if item == "Half ":
                raise ModelError("Claude did not answer: overloaded")

    monkeypatch.setattr(FakeModelSession, "send", fail)
    with client_for(claude).websocket_connect(WS) as websocket:
        websocket.receive_json()
        reason = f"Claude did not answer: overloaded\n{STARTS_OVER}"
        assert say(websocket, "a") == [text("Half "), {"type": "error", "message": reason}]
        assert say(websocket, "b") == [text("Again"), END]
    assert len(claude.system_prompts) == 2
    entries = answers_logged(tmp_path / "ai-interviewer-data")
    assert [entry["error"] for entry in entries] == ["ModelError", None]


@pytest.mark.parametrize("stop_the_app", [False, True])
def test_the_session_is_closed_when_the_page_or_the_app_goes(
    monkeypatch: pytest.MonkeyPatch, stop_the_app: bool
) -> None:
    # Longer than the app waits when it stops, or an answer that is still arriving.
    delay = 60 if stop_the_app else 0.05
    claude = FakeModelClient({"interviewer": [["word "] * 1000]}, delay=delay)
    sessions: list[FakeModelSession] = []
    create = FakeModelSession.__init__

    def remember(self: FakeModelSession, *args: Any, **kwargs: Any) -> None:
        create(self, *args, **kwargs)
        sessions.append(self)

    monkeypatch.setattr(FakeModelSession, "__init__", remember)
    with socket.create_server((HOST, 0)) as listener:
        address = f"{HOST}:{listener.getsockname()[1]}"
        config = uvicorn.Config(fake_app(claude), log_config=None, timeout_graceful_shutdown=1)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, args=([listener],))
        thread.start()
        try:
            with connect(
                f"ws://{address}/ws", origin=f"http://{address}", close_timeout=1
            ) as websocket:
                websocket.recv(timeout=10)
                websocket.send(json.dumps(text("Tell me a lot")))
                if stop_the_app:
                    give_up = time.monotonic() + 10
                    while not claude.prompts and time.monotonic() < give_up:
                        time.sleep(0.01)
                    server.should_exit = True
                    thread.join(timeout=20)
                    assert not thread.is_alive()
                else:
                    websocket.recv(timeout=10)
            give_up = time.monotonic() + 10
            while not sessions[0].closed and time.monotonic() < give_up:
                time.sleep(0.01)
            assert sessions[0].closed
        finally:
            server.should_exit = True
            thread.join(timeout=20)
