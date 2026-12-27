"""The voice loop without speech models, a microphone, a browser or Claude."""

import asyncio
import json
import socket
import urllib.request
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import bench
import loop
import pytest
import slowdown
from fake_model import FakeModelClient
from loop import Conversation, Listener, Turn

from interviewer.model import ModelError, Reply

LOUD, QUIET = b"\1" * (2 * loop.FRAME), bytes(2 * loop.FRAME)


def frames(seconds: float) -> int:
    return round(seconds / loop.FRAME_SECONDS)


def hear(frame: bytes) -> float:
    return float(frame == LOUD)


def test_speech_is_cut_at_a_pause_and_the_turn_ends_at_a_longer_one() -> None:
    listener = Listener(hear)
    stretches = []
    script = [(QUIET, 2.0), (LOUD, 1.0), (QUIET, 0.4), (LOUD, 0.5), (QUIET, 0.6)]
    for frame, seconds in script:
        for _ in range(frames(seconds)):
            assert not listener.turn_over
            stretches.append(listener.feed(frame))
    cut = [stretch for stretch in stretches if stretch]
    assert [stretch.count(LOUD) for stretch in cut] == [frames(1.0), frames(0.5)]
    lead = frames(loop.LEAD)
    assert cut[0].startswith(QUIET * lead + LOUD)  # and not all of the 2 seconds before
    while not listener.turn_over:
        listener.feed(QUIET)
    assert listener.silence == pytest.approx(loop.TURN_END, abs=loop.FRAME_SECONDS)


def test_speech_that_gets_softer_goes_on_and_soft_sounds_do_not_start_it() -> None:
    listener = Listener(lambda frame: frame[0] / 100)
    listener.feed(bytes([40]))
    assert not listener.any_speech
    listener.feed(bytes([60]))
    listener.feed(bytes([40]))
    assert listener.any_speech and listener.silence == 0


def test_sentences_come_as_soon_as_they_are_complete() -> None:
    async def stream() -> AsyncIterator[str | Reply]:
        for piece in ("I ", "see. Wh", "y 1.5 seconds? ", "Tell me"):
            got.append(piece)
            yield piece
        yield Reply("all of it")

    async def collect() -> None:
        async for sentence in loop.sentences(stream()):
            got.append([sentence])

    got: list[object] = []
    asyncio.run(collect())
    assert got == [
        "I ",
        "see. Wh",
        ["I see."],
        "y 1.5 seconds? ",
        ["Why 1.5 seconds?"],
        "Tell me",
        ["Tell me"],
    ]


class FakePage:
    """Plays each sentence at once and speaks the scripted turns when it is listening."""

    def __init__(self, turns: list[list[bytes]]) -> None:
        self._turns = iter(turns)
        self._out: asyncio.Queue[bytes | str | None] = asyncio.Queue()
        self.shown: list[dict[str, str]] = []
        self.sounds: list[bytes] = []

    async def send(self, message: str | bytes) -> None:
        if isinstance(message, bytes):
            self.sounds.append(message)
            self._out.put_nowait(json.dumps({"starts_in": 0.01}))
            return
        self.shown.append(json.loads(message))
        state = self.shown[-1].get("state")
        if state == "end":
            self._out.put_nowait(LOUD)  # spoke too early: not heard
            self._out.put_nowait(json.dumps({"played": True}))
        elif state == "listening":
            for frame in next(self._turns, [None]):
                self._out.put_nowait(frame)

    async def __aiter__(self) -> AsyncIterator[bytes | str]:
        while (message := await self._out.get()) is not None:
            yield message


def talk(page: FakePage, client: FakeModelClient, transcribe: Callable[[bytes], str]) -> list[Turn]:
    turns: list[Turn] = []

    async def run() -> None:
        def speak(sentence: str) -> tuple[bytes, float]:
            return sentence.encode(), 1.0

        conversation = Conversation(page, Listener(hear), transcribe, speak, turns.append)
        running = asyncio.create_task(conversation.run(client))
        receiving = asyncio.create_task(conversation.receive())
        await asyncio.wait((running, receiving), return_when=asyncio.FIRST_COMPLETED)
        receiving.cancel()
        if running.done():
            await running
        running.cancel()

    asyncio.run(asyncio.wait_for(run(), 10))
    return turns


PAUSE = [QUIET] * frames(1.0)
SHORT_PAUSE = [QUIET] * frames(0.4)


def test_a_conversation() -> None:
    noise = [LOUD, *PAUSE]
    answer = [*[LOUD] * 30, *SHORT_PAUSE, *[LOUD] * 40, *PAUSE]
    page = FakePage([noise, answer])
    client = FakeModelClient({"interviewer": [["I see. ", "And why? "]]})
    words = {1: "", 30: "It is a cache.", 40: "It saves time."}
    turns = talk(page, client, lambda sound: words[sound.count(LOUD)])
    assert client.prompts == [("interviewer", "It is a cache. It saves time.")]
    assert page.sounds == [loop.GREETING.encode(), b"I see.", b"And why?"]
    assert [message for message in page.shown if "state" not in message] == [
        {"interviewer": loop.GREETING},
        {"you": "It is a cache. It saves time."},
        {"interviewer": "I see."},
        {"interviewer": "And why?"},
    ]
    (turn,) = turns  # the greeting is not measured
    assert turn.texts == ["I see.", "And why?"]
    assert all(seconds >= 0 for seconds in turn.stages)


def test_an_empty_answer_is_shown_as_an_error() -> None:
    page = FakePage([[LOUD, *PAUSE]])
    with pytest.raises(ModelError, match="empty answer"):
        talk(page, FakeModelClient({"interviewer": [[]]}), lambda sound: "words")
    assert page.shown[-1] == {"error": "Claude gave an empty answer"}


def turn(claude: float, question: str = "Why?") -> Turn:
    """First sound 1 + claude seconds after the speech; the second sentence comes 0.5 s late."""
    begin = 10.0
    return Turn(
        spoke=begin,
        ended=begin + 0.7,
        heard=begin + 0.75,
        written=begin + 0.75 + claude,
        voiced=begin + 0.95 + claude,
        texts=["I see.", question],
        work=[0.2, 1.0],
        lengths=[1.0, 2.0],
        starts=[begin + 1 + claude, begin + 2.5 + claude],
    )


def test_the_report_has_the_stages_and_the_targets() -> None:
    text = loop.report([turn(0.4), turn(0.2), turn(1.0)], "--threads 4")
    assert "| 1 | 0.70 | 0.05 | 0.40 | 0.20 | 0.05 | 1.40 | 2.90 | 0.40 | 0.50 |" in text
    assert "| Median | 0.70 | 0.05 | 0.40 | 0.20 | 0.05 | 1.40 | 2.90 | 0.40 | 0.50 |" in text
    assert "T-11, first sound: median 1.40 s, target 1.5 s: met" in text
    assert "T-12, question: median 2.90 s and p90 3.38 s, targets 2.0 s and 3.0 s: missed" in text
    assert "Options: --threads 4" in text


def test_without_a_question_mark_the_first_sentence_counts() -> None:
    text = loop.report([turn(0.4, "Tell me.")], "")
    assert "T-12, question: median 1.40 s and p90 1.40 s" in text
    assert "3.0 s: met" in text


def test_the_script_saves_the_times_but_no_words(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    full_speed: list[bool] = []
    settings: list[object] = []

    def load_speech(folder: Path, threads: int) -> tuple[Any, Any]:
        settings.append(threads)
        return (lambda sound: "secret words"), (lambda sentence: (b"", 1.0))

    async def serve(client: object, make: Callable[[Any], Conversation]) -> None:
        conversation = make(FakePage([]))
        for _ in range(2):
            conversation._turn_done(turn(0.4, "What is the secret?"))

    monkeypatch.setattr(slowdown, "set_full_speed", full_speed.append)
    monkeypatch.setattr(loop, "load_speech", load_speech)
    monkeypatch.setattr(loop, "load_vad", lambda: hear)
    monkeypatch.setattr(loop, "serve", serve)
    data = tmp_path / "ai-interviewer-data"
    (data / "voice").mkdir(parents=True)
    assert loop.main(["--threads", "4", "--full-speed"]) == 0
    assert (settings, full_speed) == ([4], [True])
    (file,) = (data / "voice").glob("loop-*.md")
    text = file.read_text(encoding="utf-8")
    assert text in capsys.readouterr().out
    assert "Options: --threads 4 --full-speed" in text and "| 2 |" in text
    log = (data / "logs" / "interviewer.log").read_text(encoding="utf-8")
    assert log.count('"voice.turn"') == 2 and '"claude": 0.4' in log
    assert "secret" not in text + log


@pytest.fixture
def port(monkeypatch: pytest.MonkeyPatch) -> int:
    """A free port; needs the package that check.bat does not install."""
    pytest.importorskip("websockets")
    monkeypatch.setattr("webbrowser.open", lambda url: True)
    with socket.create_server(("127.0.0.1", 0)) as free:
        number = int(free.getsockname()[1])
    monkeypatch.setattr(loop, "PORT", number)
    return number


def test_only_the_page_itself_can_talk(port: int) -> None:
    from websockets.asyncio.client import connect
    from websockets.exceptions import InvalidStatus

    def make(page: Any) -> Conversation:
        return Conversation(page, Listener(hear), str, lambda text: (text.encode(), 1.0), print)

    async def run() -> None:
        serving = asyncio.create_task(loop.serve(FakeModelClient({}), make))
        url = f"127.0.0.1:{port}"
        while True:
            try:
                page = await asyncio.to_thread(urllib.request.urlopen, f"http://{url}")
                break
            except OSError:
                await asyncio.sleep(0.02)
        with page:
            assert page.headers["Content-Type"] == "text/html; charset=utf-8"
            assert b"Voice loop prototype" in page.read()
        with pytest.raises(InvalidStatus, match="403"):
            await connect(f"ws://{url}/talk", origin="http://elsewhere.example")
        async with connect(f"ws://{url}/talk", origin=f"http://{url}") as talk:
            assert json.loads(await talk.recv()) == {"interviewer": loop.GREETING}
            assert await talk.recv() == loop.GREETING.encode()
        await serving  # it ends when the page is closed

    asyncio.run(asyncio.wait_for(run(), 10))


def test_a_port_in_use_is_explained(port: int) -> None:
    with socket.create_server(("127.0.0.1", port)):
        with pytest.raises(bench.BenchError, match=f"cannot use port {port}"):
            asyncio.run(loop.serve(FakeModelClient({}), lambda _: pytest.fail("no page")))


def test_a_turn_end_before_the_cut_is_refused() -> None:
    with pytest.raises(SystemExit):
        loop.main(["--silence", "0.1"])


def test_the_page_speaks_the_same_language() -> None:
    page = (Path(loop.__file__).parent / "loop.html").read_text(encoding="utf-8")
    assert f"new Int16Array({loop.FRAME})" in page
    assert f"sampleRate: {bench.SAMPLE_RATE}" in page
    for name in ("starts_in", "played: true", 'state === "end"', 'state === "listening"'):
        assert name in page
