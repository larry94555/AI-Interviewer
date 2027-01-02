"""The microphone of the page, with a fake Whisper and made up chances of speech. No test here
waits for a time: a silence is a piece of sound."""

import asyncio
import base64
import threading
from collections.abc import Callable
from typing import Any

import pytest
from fake_model import fake_app
from fastapi.testclient import TestClient

from interviewer import microphone
from interviewer.microphone import Listening, SpeechModels
from interviewer.protocol import (
    Audio,
    EndTurn,
    Error,
    Heard,
    Hold,
    Microphone,
    ServerMessage,
    Speech,
)
from interviewer.speech import SAMPLE_RATE, SECOND, Recognizer, SpeechError
from interviewer.speech import Heard as Text

ON, OFF = Microphone(on=True), Microphone(on=False)
SPEECH, SILENCE = b"\x00\x40", b"\x00\x00"


def audio(pcm: bytes) -> Audio:
    return Audio(rate=SAMPLE_RATE, pcm=base64.b64encode(pcm))  # as it arrives


def sound(sample: bytes, seconds: float) -> Audio:
    return audio(sample * round(seconds * SAMPLE_RATE))


def loud(heard: bytes, terms: str) -> Text:
    """Instead of the words, how many tenths of a second were heard, and the key terms."""
    return Text(f"{terms}{round(10 * len(heard) / SECOND)}", complete=True)


@pytest.fixture(autouse=True)
def events(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level("INFO", logger="interviewer")
    return caplog


@pytest.fixture(autouse=True)
def fake_models(monkeypatch: pytest.MonkeyPatch) -> Callable[[Any], None]:
    def use(hear: Any) -> None:
        monkeypatch.setattr(microphone, "load_speech", lambda: Recognizer(hear))

    use(loud)
    monkeypatch.setattr(microphone, "load_vad", lambda: lambda: lambda frame: float(any(frame)))
    return use


class Page:
    """Stands in for the page: what it sends, and what it got."""

    def __init__(self, models: SpeechModels, terms: str = "") -> None:
        self.got: asyncio.Queue[ServerMessage] = asyncio.Queue()
        self.listening = Listening(models, lambda: terms, self.got.put)
        self.take = self.listening.take

    async def next(self) -> ServerMessage:
        return await asyncio.wait_for(self.got.get(), 20)

    async def heard(self, turn: int, final: bool = False) -> Heard:
        """The next text of this answer. Others can come before it."""
        while True:
            message = await self.next()
            assert isinstance(message, Heard)
            if (message.turn, message.final) == (turn, final):
                return message


def talk(script: Callable[[Page], Any], terms: str = "") -> None:
    async def run() -> None:
        page = Page(SpeechModels(), terms)
        running = asyncio.create_task(page.listening.run())
        try:
            await script(page)
            assert not running.done()
        finally:
            running.cancel()

    asyncio.run(run())


async def switched_on(page: Page) -> None:
    page.take(ON)
    assert await page.next() == ON


def test_each_answer_becomes_text_and_nothing_is_lost_between_two(
    monkeypatch: pytest.MonkeyPatch, events: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("INTERVIEWER_TURN_PAUSE_MS", "500")

    async def script(page: Page) -> None:
        page.take(sound(SPEECH, 1))  # it is not on yet
        page.take(EndTurn())
        await switched_on(page)
        page.take(ON)  # it is on already
        pause = SILENCE * (SAMPLE_RATE * 6 // 10)
        # Both answers in one piece: the second begins in the rest of the first.
        page.take(audio(SPEECH * 2 * SAMPLE_RATE + pause + SPEECH * SAMPLE_RATE + pause))
        await page.heard(1)  # the page knows at once
        await page.heard(2)
        one, two = await page.heard(1, final=True), await page.heard(2, final=True)
        assert one.text.startswith("terms 2") and two.text.startswith("terms 1")
        page.take(OFF)

    talk(script, "terms ")
    names = [record.getMessage() for record in events.records]
    assert names.count("vad.turn_end") == 2
    assert names.count("mic.on") == names.count("mic.off") == 1


def test_an_answer_is_held_open_and_ended_by_key() -> None:
    async def script(page: Page) -> None:
        await switched_on(page)
        page.take(EndTurn())  # nothing was said yet
        page.take(Hold(on=True))
        page.take(sound(SPEECH, 0.5))
        page.take(sound(SILENCE, 60))
        await page.heard(1)
        page.take(EndTurn())
        await page.heard(1, final=True)
        page.take(sound(SPEECH, 0.5))  # the key is still down
        page.take(sound(SILENCE, 60))
        await page.heard(2)
        page.take(Hold(on=False))
        page.take(sound(SILENCE, 3))
        await page.heard(2, final=True)

    talk(script)


def test_speech_over_the_voice_is_noticed_once(events: pytest.LogCaptureFixture) -> None:
    async def script(page: Page) -> None:
        await switched_on(page)
        for over in (True, False):
            page.take(Speech(on=over))
            page.take(sound(SPEECH, 0.1))  # with the voice, that is too short
            if over:
                assert page.got.empty() and page.listening.since_barge_in() is None
            page.take(sound(SPEECH, 0.5))
            page.take(Speech(on=False))  # the page has stopped it
            since = page.listening.since_barge_in()
            assert (since is not None and since >= 0) == over
            assert page.listening.since_barge_in() is None
            page.take(EndTurn())
        page.take(Speech(on=True))
        page.take(sound(SPEECH, 0.1))  # also in an answer that began to be waited for before
        await page.heard(2, final=True)
        assert page.got.empty()

    talk(script)
    [noticed] = [r for r in events.records if r.getMessage() == "bargein.detected"]
    assert vars(noticed)["fields"] == {"by": "speech", "speech": 0.128}


def test_text_comes_while_the_user_speaks_and_the_last_words_when_it_is_switched_off() -> None:
    async def script(page: Page) -> None:
        await switched_on(page)
        page.take(sound(SPEECH, 1.5))
        await page.heard(1)
        partial = await page.next()
        assert isinstance(partial, Heard) and partial.text and not partial.final
        page.take(sound(SPEECH, 0.5))
        page.take(OFF)
        assert await page.heard(1, final=True) == Heard(turn=1, text="20", final=True)
        page.take(sound(SPEECH, 1))
        await switched_on(page)  # and again

    talk(script)


def test_the_pause_is_read_each_time(monkeypatch: pytest.MonkeyPatch) -> None:
    async def script(page: Page) -> None:
        for pause, number in (("400", 1), ("5000", 3)):  # 2 had begun to wait for speech
            monkeypatch.setenv("INTERVIEWER_TURN_PAUSE_MS", pause)
            await switched_on(page)
            page.take(sound(SPEECH, 0.5))
            page.take(sound(SILENCE, 1))
            await page.heard(number)
            if number == 1:
                await page.heard(1, final=True)
                page.take(OFF)
        page.take(sound(SILENCE, 4.5))
        await page.heard(3, final=True)

    talk(script)


def test_what_was_heard_is_kept_when_whisper_fails(fake_models: Callable[[Any], None]) -> None:
    def hear(heard: bytes, terms: str) -> Text:
        if len(heard) > 1.2 * SECOND:
            raise SpeechError("Whisper cannot")
        return Text("the first words", complete=True)

    async def script(page: Page) -> None:
        await switched_on(page)
        page.take(sound(SPEECH, 1.1))
        await page.heard(1)
        assert await page.next() == Heard(turn=1, text="the first words")
        page.take(sound(SPEECH, 0.5))
        page.take(EndTurn())
        assert await page.next() == Error(message="Whisper cannot")
        last = Heard(turn=1, text="the first words", final=True, complete=False)
        assert await page.next() == last

    fake_models(hear)
    talk(script)


@pytest.mark.parametrize(("complete", "control"), [(True, "repeat"), (False, None)])
def test_a_control_is_recognized_in_a_complete_text(
    fake_models: Callable[[Any], None], complete: bool, control: Any
) -> None:
    async def script(page: Page) -> None:
        await switched_on(page)
        page.take(sound(SPEECH, 1.1))
        await page.heard(1)
        partial = await page.next()
        assert isinstance(partial, Heard) and partial.control is None  # more can follow
        page.take(EndTurn())
        assert (await page.heard(1, final=True)).control == control

    fake_models(lambda heard, terms: Text("Repeat that.", complete))
    talk(script)


def test_why_it_cannot_be_switched_on_is_told_and_it_can_be_tried_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail() -> Recognizer:
        raise SpeechError("no download")

    async def script(page: Page) -> None:
        monkeypatch.setattr(microphone, "load_speech", fail)
        page.take(ON)
        assert await page.next() == Error(message="The microphone is off: no download")
        assert await page.next() == OFF
        monkeypatch.setattr(microphone, "load_speech", lambda: Recognizer(loud))
        await switched_on(page)
        page.take(Audio(rate=48_000, pcm=b""))
        error = await page.next()
        assert isinstance(error, Error) and "must have 16000 Hz" in error.message
        assert await page.next() == OFF

    talk(script)


def test_switched_off_while_the_models_load_it_stays_off_and_they_load_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded: list[int] = []
    go_on = threading.Event()

    def slow() -> Recognizer:
        go_on.wait(20)
        loaded.append(1)
        return Recognizer(loud)

    async def script(page: Page) -> None:
        page.take(ON)
        await asyncio.sleep(0)  # the loading begins
        page.take(OFF)
        go_on.set()
        while not page.listening._loaded:
            await asyncio.sleep(0.01)
        assert page.got.empty()
        await switched_on(page)
        assert loaded == [1]

    monkeypatch.setattr(microphone, "load_speech", slow)
    talk(script)


def test_the_page_reaches_it_over_its_connection() -> None:
    url = "http://127.0.0.1:8760"
    client = TestClient(fake_app(), base_url=url, headers={"origin": url})
    with client.websocket_connect("ws://127.0.0.1:8760/ws") as websocket:
        assert [websocket.receive_json()["type"] for _ in range(2)] == ["hello", "state"]
        for message in (ON, sound(SPEECH, 0.5), EndTurn()):
            websocket.send_text(message.model_dump_json())
        # The sound can come before the microphone is on, and is then not heard.
        assert websocket.receive_json() == {"type": "microphone", "on": True}
        websocket.send_text(sound(SPEECH, 0.5).model_dump_json())
        websocket.send_text(EndTurn().model_dump_json())
        while not (heard := websocket.receive_json())["final"]:
            pass
        assert heard["text"] == "5"


def test_a_failure_of_the_voice_detection_only_switches_it_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def chance(frame: bytes) -> float:
        if frame[0] == 1:
            raise RuntimeError("ONNX")
        return float(any(frame))

    def cannot_load() -> None:
        raise ImportError("no module")

    async def script(page: Page) -> None:
        for name, works in (("load_vad", lambda: lambda: chance), ("load_speech", fake)):
            monkeypatch.setattr(microphone, name, cannot_load)
            page.take(ON)
            assert isinstance(await page.next(), Error) and await page.next() == OFF
            monkeypatch.setattr(microphone, name, works)
        await switched_on(page)
        page.take(sound(SPEECH, 0.5))
        await page.heard(1)
        page.take(sound(b"\x01\x01", 0.5))
        error = await page.next()
        assert isinstance(error, Error) and "speech models failed" in error.message
        assert await page.next() == OFF
        # Whisper hears also what came after the piece that it failed on.
        last = Heard(turn=1, text="9", final=True, complete=False)  # the user was not done
        assert await page.heard(1, final=True) == last
        await switched_on(page)  # and it can be tried again

    def fake() -> Recognizer:
        return Recognizer(loud)

    talk(script)


def test_an_unexpected_failure_of_whisper_ends_nothing(
    fake_models: Callable[[Any], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    def hear(heard: bytes, terms: str) -> Text:
        raise RuntimeError("unexpected")

    async def script(page: Page) -> None:
        await switched_on(page)
        page.take(sound(SPEECH, 0.5))
        page.take(EndTurn())
        await page.heard(1)
        error = await page.next()
        assert error == Error(message="What you said could not be turned into text.")
        assert await page.heard(1, final=True) == Heard(turn=1, text="", final=True, complete=False)

    fake_models(hear)
    talk(script)


def test_a_pause_gives_the_text_that_the_answer_has_if_nothing_follows(
    fake_models: Callable[[Any], None],
) -> None:
    def hear(heard: bytes, terms: str) -> Text:
        words = loud(heard, terms).text
        return Text("Hold on." if words in ("5", "8") else words, complete=words != "20")

    async def script(page: Page) -> None:
        await switched_on(page)
        said: list[Heard] = []
        for seconds in (1.5, 1, 0.2):  # the second pause comes after 3.3 s with the silences
            page.take(sound(SPEECH, seconds))
            page.take(sound(SILENCE, 1.5))
            while not said or not said[-1].paused:
                said.append(await page.heard(1))
            page.take(sound(SILENCE, 0.5))  # that is told once
            paused = said.pop()
            said.clear()
        page.take(EndTurn())
        assert await page.next() == Heard(turn=1, text=paused.text, final=True)

        # Neither a control that is no answer, nor a text that can lack something.
        for turn, seconds in ((2, 0.5), (3, 1.7)):
            page.take(sound(SPEECH, seconds))
            page.take(sound(SILENCE, 1.5))
            page.take(EndTurn())
            while not (message := await page.next()).final:  # type: ignore[union-attr]
                assert isinstance(message, Heard) and not message.paused
            assert message.turn == turn  # type: ignore[union-attr]

    fake_models(hear)
    talk(script)
