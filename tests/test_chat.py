"""The chat over the WebSocket of the real server, with a stand-in for Claude."""

import asyncio
import json
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, FakeModelSession, ScriptedAnswer, fake_app
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol
from websockets.sync.client import ClientConnection, connect

from interviewer.chat import STARTS_OVER, Chat
from interviewer.config import load_config
from interviewer.logs import setup_logging
from interviewer.model import ModelError, Reply
from interviewer.regenerate import Regenerator
from interviewer.server import HOST, new_server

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


def wait_for(happened: Callable[[], object]) -> None:
    give_up = time.monotonic() + 10
    while not happened():
        assert time.monotonic() < give_up
        time.sleep(0.01)


class Recording(FakeModelClient):
    """Knows which sessions are open. ``start_up`` is how long it takes to open one.

    ``clean_up`` is how long it takes to close one, as the SDK waits for Claude Code to exit.
    """

    def __init__(self, delay: float, start_up: float = 0, clean_up: float = 0.1) -> None:
        super().__init__({"interviewer": [["word "] * 1000] * 2}, delay)
        self.start_up = start_up
        self.clean_up = clean_up
        self.events: list[str] = []

    @asynccontextmanager
    async def open_session(self, *args: Any, **kwargs: Any) -> AsyncIterator[FakeModelSession]:
        self.events.append("starting")
        try:
            await asyncio.sleep(self.start_up)
            async with super().open_session(*args, **kwargs) as session:
                yield session
        finally:
            self.events.append("closing")
            await asyncio.sleep(self.clean_up)
            self.events.append("closed")


@contextmanager
def running(claude: FakeModelClient) -> Iterator[tuple[ClientConnection, Callable[[], None]]]:
    """A page that is connected to the running app, and what stops the app."""
    setup_logging(load_config().settings)
    with socket.create_server((HOST, 0)) as listener:
        address = f"{HOST}:{listener.getsockname()[1]}"
        server = new_server(fake_app(claude))
        thread = threading.Thread(target=server.run, args=([listener],))
        thread.start()

        def stop() -> None:
            server.should_exit = True
            thread.join(timeout=20)
            assert not thread.is_alive()

        try:
            origin = f"http://{address}"
            with connect(f"ws://{address}/ws", origin=origin, close_timeout=1) as page:
                page.recv(timeout=10)
                yield page, stop
        finally:
            stop()


@pytest.mark.parametrize(
    ("claude", "prompts"),
    [
        (Recording(delay=0, start_up=60), 0),  # closed while Claude is starting
        (Recording(delay=60), 1),  # before the first word
        (Recording(delay=0.05), 1),  # while the answer is arriving
    ],
)
def test_claude_is_stopped_at_once_when_the_page_is_closed(claude: Recording, prompts: int) -> None:
    with running(claude) as (page, _):
        page.send(json.dumps(text("Tell me a lot")))
        page.send(json.dumps(text("And then this")))  # must not be begun any more
        if claude.delay == 0.05:
            page.recv(timeout=10)
        wait_for(lambda: claude.events and len(claude.prompts) == prompts)
        assert claude.events == ["starting"]
        page.close()
        wait_for(lambda: "closed" in claude.events)  # the app itself goes on
        time.sleep(0.2)
        assert claude.events == ["starting", "closing", "closed"]
        assert len(claude.prompts) == prompts


class Failing(Recording):
    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        super().next_answer(role, prompt)
        raise ModelError("Claude did not answer: overloaded")


def test_a_page_closed_after_an_error_does_not_break_off_the_cleanup() -> None:
    claude = Failing(delay=0, clean_up=0.5)
    with running(claude) as (page, _):
        page.send(json.dumps(text("Tell me a lot")))
        page.send(json.dumps(text("And then this")))  # must not be begun any more
        wait_for(lambda: "closing" in claude.events)
        page.close()
        wait_for(lambda: "closed" in claude.events)
        time.sleep(0.2)
        assert claude.events == ["starting", "closing", "closed"]
        assert len(claude.prompts) == 1


def test_claude_is_stopped_when_the_app_stops() -> None:
    claude = Recording(delay=60)
    with running(claude) as (page, stop):
        page.send(json.dumps(text("Tell me a lot")))
        wait_for(lambda: claude.prompts)
        stop()
        assert claude.events == ["starting", "closing", "closed"]


def test_an_error_in_the_app_ends_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(*_: object) -> None:
        raise RuntimeError("a bug")

    monkeypatch.setattr(Chat, "answer", fail)
    page = client_for(FakeModelClient({}))
    with pytest.raises(RuntimeError, match="a bug"), page.websocket_connect(WS) as websocket:
        websocket.receive_json()
        websocket.send_json(text("a"))
        websocket.receive_json()


def test_the_app_stops_properly_while_a_page_is_closing(monkeypatch: pytest.MonkeyPatch) -> None:
    # The connection takes a moment to close, as it can on Windows, and the app stops meanwhile.
    closing = threading.Event()
    lost = WebSocketsSansIOProtocol.connection_lost

    def lose_later(self: WebSocketsSansIOProtocol, error: Exception | None) -> None:
        closing.set()
        self.loop.call_later(0.5, lost, self, error)

    ended: list[bool] = []

    async def stop_writing(_: Regenerator) -> None:
        ended.append(True)

    monkeypatch.setattr(WebSocketsSansIOProtocol, "connection_lost", lose_later)
    monkeypatch.setattr(Regenerator, "stop", stop_writing)
    with running(FakeModelClient({})) as (page, stop):
        page.close()
        assert closing.wait(timeout=10)
        stop()
    assert ended == [True]  # the last step of the app, which an error before it would skip
