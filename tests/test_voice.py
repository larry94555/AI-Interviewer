"""The voice of the interviewer, with a fake Kokoro in all tests but one.

No test waits for a time."""

import asyncio
import base64
import hashlib
import io
import os
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy
import pytest
from fake_model import fake_app
from fastapi.testclient import TestClient

from interviewer import server, speech, voice
from interviewer.jobs import Once
from interviewer.protocol import (
    Audio,
    End,
    Error,
    Interrupt,
    ServerMessage,
    Speech,
    State,
    Text,
    Voice,
)
from interviewer.voice import Sentences, Speak, Speaking, VoiceError, to_speak

# Of the user, before the tests get a home of their own: both are downloaded once and then kept.
WHISPER = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
KOKORO = Path.home() / "ai-interviewer-data" / "voice" / "models"

BUSY, IDLE = State(state="busy"), State(state="idle")
RATE = 1000


def fake_speak(sentence: str) -> tuple[bytes, int]:
    """Instead of the sound, the sentence, so that a test can read it."""
    return sentence.encode("utf-16-le"), RATE


def audio(sentence: str) -> Audio:
    return Audio(rate=RATE, pcm=base64.b64encode(fake_speak(sentence)[0]))


@pytest.fixture(autouse=True)
def events(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level("INFO", logger="interviewer")
    return caplog


def fields(events: pytest.LogCaptureFixture, name: str) -> list[dict[str, Any]]:
    return [vars(r)["fields"] for r in events.records if r.getMessage() == name]


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        ("Hello. Why is it fast?", ["Hello.", "Why is it fast?"]),
        ("It uses tree.py, e.g. TopicTree, i.e. A tree.", None),
        ("You call save() etc. and wait.", None),
        ('You said "it waits." Why?', ['You said "it waits."', "Why?"]),
        ("Version 3.12 is new! So?", ["Version 3.12 is new!", "So?"]),
        ("First\n\nsecond", ["First", "second"]),
        ("**Well** done: `walk` … ?", ["Well done: walk … ?"]),
        ("... \n* - \n", []),
        ("", []),
    ],
)
def test_a_text_becomes_sentences_however_it_is_cut(text: str, sentences: list[str] | None) -> None:
    for size in (1, 3, 1000):
        cutter, got = Sentences(), []
        for at in range(0, len(text), size):
            got += cutter.feed(text[at : at + size])
        got += cutter.rest()
        assert "".join(got) == text  # so that it is known how much of it was spoken
        cleaned = [to_speak(sentence) for sentence in got]
        assert [s for s in cleaned if s] == ([text] if sentences is None else sentences)
        assert cutter.rest() == []


class Page:
    """Stands in for the page: what it gets from the voice."""

    def __init__(self, load: Callable[[], Speak]) -> None:
        self.got: asyncio.Queue[ServerMessage] = asyncio.Queue()  # without ``Speech``
        self.all: list[ServerMessage] = []
        self.speaking = Speaking(Once(load), self._get)

    async def _get(self, message: ServerMessage) -> None:
        self.all.append(message)
        if not isinstance(message, Speech):
            self.got.put_nowait(message)

    async def next(self) -> ServerMessage:
        return await asyncio.wait_for(self.got.get(), 20)

    async def follow(self, *messages: ServerMessage | str) -> None:
        for message in messages:
            await self.speaking.follow(Text(text=message) if isinstance(message, str) else message)


def talk(script: Callable[[Page], Any], load: Callable[[], Speak] = lambda: fake_speak) -> None:
    async def run() -> None:
        page = Page(load)
        running = asyncio.create_task(page.speaking.run())
        try:
            await script(page)
            assert not running.done()
        finally:
            running.cancel()

    asyncio.run(run())


async def switched_on(page: Page) -> None:
    await page.speaking.switch(True)
    assert await page.next() == Voice(on=True)


def test_a_sentence_is_heard_while_the_next_one_is_still_being_written(
    events: pytest.LogCaptureFixture,
) -> None:
    async def script(page: Page) -> None:
        await page.follow(BUSY, "Not heard. ", End())  # the voice is off
        await switched_on(page)
        await page.follow(BUSY, "Secret one. Wh")
        assert await page.next() == audio("Secret one.")
        await page.follow("y?", End())
        assert await page.next() == audio("Why?")
        await page.follow("Take your time.", End())  # what the app says after a silence
        assert await page.next() == audio("Take your time.")
        assert page.got.empty()

    talk(script)
    assert [f["complete"] for f in fields(events, "tts.first_audio")] == [False, True]
    assert [f["number"] for f in fields(events, "tts.sentence.start")] == [1, 2, 1]
    assert "Secret" not in str([vars(record) for record in events.records])


def test_what_is_over_is_not_said_any_more() -> None:
    may_speak, began = threading.Event(), threading.Event()

    def slow(sentence: str) -> tuple[bytes, int]:
        if sentence == "Slow.":
            began.set()
            assert may_speak.wait(20)
        return fake_speak(sentence)

    async def script(page: Page) -> None:
        await switched_on(page)
        await page.follow(BUSY, "One.", End())
        assert await page.next() == audio("One.")
        await page.follow("Slow.", End(), "Waits.", End())
        assert await asyncio.to_thread(began.wait, 20)
        await page.follow(BUSY)  # the user has answered
        assert await page.next() == Interrupt()
        may_speak.set()
        await page.follow("Two.", End())
        assert await page.next() == audio("Two.")
        await page.speaking.switch(False)
        assert await page.next() == Interrupt()
        await page.follow(BUSY, "Three.", End())
        await switched_on(page)
        assert page.got.empty()

    talk(script, lambda: slow)


def test_the_page_knows_that_sound_comes_until_all_of_it_is_sent() -> None:
    may_speak = threading.Event()
    begins, ends = Speech(on=True), Speech(on=False)

    def slow(sentence: str) -> tuple[bytes, int]:
        assert may_speak.wait(20)
        return fake_speak(sentence)

    async def script(page: Page) -> None:
        await switched_on(page)
        await page.follow(BUSY, "... ", End())  # nothing to say
        page.all.clear()
        await page.follow(BUSY, "One. Two.", End())
        assert page.all == [begins]  # although there is no sound yet
        may_speak.set()
        await page.next()
        await page.next()
        while page.all[-1] != ends:
            await asyncio.sleep(0.01)
        assert page.all == [begins, audio("One."), audio("Two."), ends]

        may_speak.clear()
        await page.follow(BUSY, "Three.", End(), BUSY)  # stopped before there is any sound
        assert page.all[4:] == [Interrupt(), begins, Interrupt()]
        may_speak.set()

    talk(script, lambda: slow)


@pytest.mark.parametrize(
    ("played", "heard"),
    [
        (0, ""),
        (0.3, ""),  # in the middle of the first word, which does not count
        (0.7, "**Well**"),
        (1.1, "**Well** done. \n"),  # in the silence after it
        (1.9, "**Well** done. \n- Why does"),
        (9, "**Well** done. \n- Why does it wait?"),
    ],
)
def test_it_is_known_how_much_was_spoken_when_the_user_breaks_in(played: float, heard: str) -> None:
    text = "**Well** done. \n- Why does it wait?"

    def speak(sentence: str) -> tuple[bytes, int]:  # a second for each, and the silence after it
        return bytes(2 * round(RATE * (1 + voice.PAUSE))), RATE

    async def script(page: Page) -> None:
        assert await page.speaking.barge_in(1) is None  # nothing is spoken
        await switched_on(page)
        await page.follow(BUSY, "Before that.", End(), text[:20], text[20:], End())
        for _ in range(3):
            assert isinstance(await page.next(), Audio)
        spoken = await page.speaking.barge_in(played)
        assert text[:spoken] == heard and spoken is not None
        assert await page.next() == Interrupt()
        assert await page.speaking.barge_in(played) is None

    talk(script, lambda: speak)


def test_after_the_user_broke_in_the_rest_of_that_text_is_not_said() -> None:
    async def script(page: Page) -> None:
        await switched_on(page)
        await page.follow(BUSY, "One. Two")
        assert await page.next() == audio("One.")
        await page.speaking.barge_in(0)
        assert await page.next() == Interrupt()
        await page.follow(" goes on. Three.", End(), "A new text.", End())
        assert await page.next() == audio("A new text.")
        assert page.got.empty()

    talk(script)


def test_a_text_can_be_said_once_more() -> None:
    async def script(page: Page) -> None:
        await switched_on(page)
        await page.follow(BUSY, "One. Two?", End())
        assert [await page.next(), await page.next()] == [audio("One."), audio("Two?")]
        for _ in range(2):  # also while it is being said
            await page.speaking.repeat("One. Two?")
            assert await page.next() == Interrupt()
            assert [await page.next(), await page.next()] == [audio("One."), audio("Two?")]
        assert await page.speaking.barge_in(0) == len("One. ")  # of it alone: that has no length
        assert page.all.count(Speech(on=True)) == 3

    talk(script)


def test_the_last_words_are_said_but_not_a_sentence_that_was_broken_off() -> None:
    async def script(page: Page) -> None:
        await switched_on(page)
        await page.follow(BUSY, "Goodbye.", End(), IDLE)
        assert await page.next() == audio("Goodbye.")
        await page.follow(BUSY, "Well. And", State(state="failed"))
        assert await page.next() == Interrupt()
        assert await page.next() == audio("Well.")
        await page.follow(IDLE)
        assert await page.next() == Interrupt()
        await page.follow(BUSY, "New.", End())  # without "And"
        assert await page.next() == audio("New.")

    talk(script)


def test_a_failure_only_switches_the_voice_off(events: pytest.LogCaptureFixture) -> None:
    loads: list[Speak | Exception] = []

    def load() -> Speak:
        loaded = loads.pop(0)
        if isinstance(loaded, Exception):
            raise loaded
        return loaded

    def broken(sentence: str) -> tuple[bytes, int]:
        raise ValueError(f"no sound for {sentence}")

    async def script(page: Page) -> None:
        loads[:] = [VoiceError("no download"), broken]
        await page.speaking.switch(True)
        await page.follow(BUSY, "It is not tried again for this.", End())
        assert await page.next() == Interrupt()  # nothing comes that the page could wait for
        assert await page.next() == Error(message="The voice is off: no download")
        assert await page.next() == Voice(on=False)
        await switched_on(page)
        await page.follow("Secret.", End())
        failed = Error(message="The voice is off: Kokoro failed. The log says more")
        assert await page.next() == Interrupt()
        assert await page.next() == failed
        assert await page.next() == Voice(on=False)
        assert page.got.empty() and not loads

    talk(script, load)
    assert [f["error"] for f in fields(events, "tts.failed")] == ["VoiceError", "ValueError"]
    assert "Secret" not in str([vars(record) for record in events.records])


def test_switched_off_and_on_while_it_loads_only_the_last_wish_counts() -> None:
    began, go_on, loads = threading.Event(), threading.Event(), []

    def load() -> Speak:
        loads.append(1)
        began.set()
        assert go_on.wait(20)
        if len(loads) == 1:
            raise VoiceError("nobody waits for this")
        return fake_speak

    async def script(page: Page) -> None:
        await page.speaking.switch(True)
        assert await asyncio.to_thread(began.wait, 20)
        await page.speaking.switch(False)
        await page.speaking.switch(True)
        await page.follow(BUSY)  # an interview that begins meanwhile changes nothing
        go_on.set()
        assert await page.next() == Voice(on=True)
        await page.follow("Hello.", End())
        assert await page.next() == audio("Hello.")
        assert page.got.empty() and len(loads) == 2

    talk(script, load)


def test_the_page_switches_it_on_over_its_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    folders = []

    def load(folder: Path) -> Speak:
        folders.append(folder)
        return fake_speak

    monkeypatch.setattr(server, "load_voice", load)
    url = "http://127.0.0.1:8760"
    client = TestClient(fake_app(), base_url=url, headers={"origin": url})
    for _ in range(2):  # it is loaded once for all pages
        with client.websocket_connect("ws://127.0.0.1:8760/ws") as websocket:
            assert [websocket.receive_json()["type"] for _ in range(2)] == ["hello", "state"]
            websocket.send_json({"type": "voice", "on": True})
            assert websocket.receive_json() == {"type": "voice", "on": True}
            websocket.send_json({"type": "finish"})
    assert folders == [Path.home() / "ai-interviewer-data" / "voice" / "models"]


def test_the_files_are_downloaded_once_and_only_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, events: pytest.LogCaptureFixture
) -> None:
    sent = [b"the model", b"the voi"]  # the second is cut off
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout: io.BytesIO(sent.pop(0)))
    files = {voice.MODEL: b"the model", voice.VOICES: b"the voices"}
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    monkeypatch.setattr(voice, "FILES", digests)

    class Kokoro:
        def __init__(self, model: str, voices: str) -> None:
            assert Path(voices).read_bytes() == b"the voices"

        def create(self, text: str, voice: str) -> tuple[Any, int]:
            return numpy.array([0, 0.5, -2], "float32"), 100

    monkeypatch.setitem(sys.modules, "kokoro_onnx", SimpleNamespace(Kokoro=Kokoro))
    folder = tmp_path / "models"
    with pytest.raises(VoiceError, match="voices-v1.0.bin is not complete"):
        voice.load_voice(folder)
    assert (folder / voice.MODEL).exists() and not (folder / voice.VOICES).exists()

    def no_network(url: str, timeout: int) -> None:
        raise OSError("no network")

    with monkeypatch.context() as patch:
        patch.setattr("urllib.request.urlopen", no_network)
        with pytest.raises(VoiceError, match="cannot download .*voices-v1.0.bin: no network"):
            voice.load_voice(folder)
    sent[:] = [b"the voices"]
    voice.load_voice(folder)
    sound, rate = voice.load_voice(folder)("Hi.")
    assert numpy.frombuffer(sound[:6], "<i2").tolist() == [0, 16383, -32767]
    assert sound[6:] == bytes(2 * 25) and rate == 100  # the silence after it
    assert [load["download"] for load in fields(events, "tts.load")] == [True, False]


def test_kokoro_speaks_so_that_whisper_understands_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real models, which are downloaded the first time."""
    monkeypatch.setenv("HF_HOME", WHISPER)
    pcm, rate = voice.load_voice(KOKORO)("Why does the scheduler wait for the database?")
    sound = numpy.frombuffer(pcm, "<i2")
    places = numpy.arange(0, len(sound), rate / speech.SAMPLE_RATE)
    sound = numpy.interp(places, numpy.arange(len(sound)), sound).astype("<i2")
    heard = speech.load_speech().hear(sound.tobytes(), "").text.lower()
    assert "scheduler" in heard and "database" in heard
