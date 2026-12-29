"""The local server with its real page and connections. No browser is opened."""

import _thread
import hashlib
import json
import re
import socket
import threading
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

import pytest
from fake_model import fake_app
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect
from websockets.sync.client import connect

from interviewer import __version__
from interviewer.cli import main
from interviewer.config import load_config
from interviewer.logs import setup_logging
from interviewer.protocol import Answer, Audio, Interrupt, client_message
from interviewer.server import HOST, STATIC

URL = f"http://{HOST}:8760"
WS = f"ws://{HOST}:8760/ws"  # in full, because TestClient has another host for a path


@pytest.fixture
def page() -> TestClient:
    return TestClient(fake_app(), base_url=URL, headers={"origin": URL})


def logged(data_dir: Path) -> list[dict[str, Any]]:
    lines = (data_dir / "logs" / "interviewer.log").read_text("utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_serve_opens_the_page_and_talks_to_it_until_ctrl_c(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with socket.create_server((HOST, 0)) as free:
        port = free.getsockname()[1]
    monkeypatch.setenv("INTERVIEWER_PORT", str(port))
    seen: dict[str, Any] = {}

    def browse(url: str) -> None:
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                seen["page"] = response.read()
            # Another address of this computer, which a server open to the network would answer.
            try:
                socket.create_connection(("127.0.0.2", port), timeout=5).close()
            except OSError:
                seen["refused"] = True
            with connect(f"ws://{HOST}:{port}/ws", origin=url) as websocket:
                seen["hello"] = json.loads(websocket.recv(timeout=10))
                websocket.recv(timeout=10)  # that there is no interview
                _thread.interrupt_main()  # Ctrl+C, while the page is still connected
                with pytest.raises(Exception, match="1012"):  # the server says that it stops
                    websocket.recv(timeout=10)
                seen["closed"] = True
        finally:
            if "closed" not in seen:
                _thread.interrupt_main()

    threads = []

    def open_browser(url: str) -> bool:
        seen["url"] = url
        threads.append(threading.Thread(target=browse, args=(url,)))
        threads[0].start()
        return True

    monkeypatch.setattr(webbrowser, "open", open_browser)
    assert main(["serve"]) == 130
    threads[0].join(timeout=15)
    url = f"http://127.0.0.1:{port}"
    assert seen.pop("page") == (STATIC / "index.html").read_bytes()
    hello = {"type": "hello", "version": __version__}
    assert seen == {"url": url, "refused": True, "hello": hello, "closed": True}
    output = capsys.readouterr().out
    assert f"The app is at {url}" in output
    assert output.endswith("The app has stopped.\n")
    events = {entry["event"]: entry for entry in logged(tmp_path / "ai-interviewer-data")}
    assert events["server.start"]["url"] == url
    assert "ws.connect" in events
    assert events["ws.disconnect"]["seconds"] >= 0


def test_a_port_in_use_is_explained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(webbrowser, "open", lambda url: pytest.fail("the browser was opened"))
    with socket.create_server((HOST, 0)) as other:
        port = other.getsockname()[1]
        monkeypatch.setenv("INTERVIEWER_PORT", str(port))
        assert main(["serve"]) == 1
    error = capsys.readouterr().err
    assert f"cannot use port {port}: " in error
    assert "set another one as port in interviewer.toml" in error
    assert logged(tmp_path / "ai-interviewer-data")[-1]["event"] == "server.start_error"


@pytest.mark.parametrize(
    ("path", "content_type"),
    [("/", "text/html"), ("/app.js", "text/javascript"), ("/app.css", "text/css")],
)
def test_the_page_comes_with_the_right_type_and_is_never_stale(
    page: TestClient, path: str, content_type: str
) -> None:
    response = page.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].split(";")[0] == content_type
    assert response.headers["cache-control"] == "no-cache"


def test_the_bundle_was_built_from_the_current_sources() -> None:
    sources = sorted((Path(__file__).parents[1] / "web").glob("*.ts"))
    # Read as text, so that the line endings that git writes on Windows do not count.
    digest = hashlib.sha256("".join(file.read_text("utf-8") for file in sources).encode())
    first_line = (STATIC / "app.js").read_text("utf-8").splitlines()[0]
    assert first_line.endswith(digest.hexdigest()), "run `npm run build` in the folder web"


@pytest.mark.parametrize("origin", ["https://example.com", "http://127.0.0.1:9999", "null", None])
def test_another_web_site_cannot_connect(tmp_path: Path, origin: str | None) -> None:
    setup_logging(load_config().settings)
    client = TestClient(fake_app(), base_url=URL, headers={"origin": origin} if origin else {})
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(WS):
        pass
    assert logged(tmp_path / "ai-interviewer-data")[-1]["event"] == "ws.refused"


def test_a_name_that_only_points_at_this_computer_is_refused() -> None:
    other = "http://example.com:8760"
    client = TestClient(fake_app(), base_url=other, headers={"origin": other})
    assert client.get("/").status_code == 400
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("ws://example.com:8760/ws"):
        pass


def test_the_page_may_also_use_the_name_localhost() -> None:
    local = "http://localhost:8760"
    client = TestClient(fake_app(), base_url=local, headers={"origin": local})
    with client.websocket_connect("ws://localhost:8760/ws") as websocket:
        assert websocket.receive_json()["type"] == "hello"


def test_every_message_gets_an_answer_and_a_bad_one_does_not_end_the_connection(
    tmp_path: Path, page: TestClient
) -> None:
    setup_logging(load_config().settings)
    not_understood = "The app did not understand a message from its page."
    with page.websocket_connect(WS) as websocket:
        websocket.receive_json()
        assert websocket.receive_json()["state"] == "idle"
        for bad in ("private words", '{"type": "shout"}', '{"type": "text"}', ""):
            websocket.send_text(bad)
            assert websocket.receive_json() == {"type": "error", "message": not_understood}
        websocket.send_bytes(b"\xff\0")
        assert websocket.receive_json() == {"type": "error", "message": not_understood}
        websocket.send_json({"type": "interrupt"})
        reply = websocket.receive_json()
        assert reply["message"] == "The app cannot do anything with interrupt yet."
    entries = logged(tmp_path / "ai-interviewer-data")
    names = [entry["event"] for entry in entries]
    assert names == ["ws.connect", *["ws.message.refused"] * 5, "ws.disconnect"]
    assert "private" not in str(entries)


def test_messages_from_the_page() -> None:
    text = client_message.validate_json('{"type": "answer", "text": "A hash map", "question": 3}')
    assert text == Answer(text="A hash map", question=3)
    audio = client_message.validate_json('{"type": "audio", "rate": 16000, "pcm": "AAH/fw=="}')
    assert isinstance(audio, Audio)
    assert audio.pcm == b"\x00\x01\xff\x7f"
    assert json.loads(audio.model_dump_json())["pcm"] == "AAH/fw=="
    assert client_message.validate_json('{"type": "interrupt"}') == Interrupt()


@pytest.mark.parametrize(
    "bad",
    [
        '{"type": "hello", "version": "1"}',  # only the server sends this
        '{"type": "text", "text": "a"}',  # this too
        '{"type": "answer", "text": "a"}',  # to which question?
        '{"type": "audio", "rate": 0, "pcm": ""}',
        '{"type": "audio", "rate": true, "pcm": ""}',
        '{"type": "audio", "rate": "16000", "pcm": ""}',
        '{"type": "audio", "rate": 16000, "pcm": "A"}',  # not base64: cut off
        '{"type": "audio", "rate": 16000, "pcm": "!!!!"}',  # not base64: other characters
        '{"type": "audio", "rate": 16000, "pcm": "AQ=="}',  # one byte, which is half a sample
        '{"type": "interrupt", "now": true}',
    ],
)
def test_messages_the_page_may_not_send(bad: str) -> None:
    with pytest.raises(ValidationError):
        client_message.validate_json(bad)


def test_both_sides_know_the_same_messages() -> None:
    folder = Path(__file__).parents[1]
    python = (folder / "src" / "interviewer" / "protocol.py").read_text("utf-8")
    page = (folder / "web" / "protocol.ts").read_text("utf-8")
    types = set(re.findall(r'type: Literal\["(\w+)"\]', python))
    assert types == set(re.findall(r'type: "(\w+)"', page))
    assert len(types) == 13
