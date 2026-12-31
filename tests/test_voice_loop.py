"""The voice loop without speech models, a microphone, a browser or Claude."""

import asyncio
import json
import socket
import struct
import urllib.request
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import bench
import loop
import pytest
import slowdown
from fake_model import FakeModelClient
from loop import Conversation, Listener, Turn

from interviewer.model import ModelClient, ModelError, Reply

LOUD, QUIET = b"\1" * (2 * loop.FRAME), bytes(2 * loop.FRAME)
RECORDED, PLAYED = 100.0, 107.0  # on the page's clock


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


def test_only_clear_speech_that_lasts_interrupts_and_its_beginning_is_kept() -> None:
    listener = Listener(lambda frame: frame[0] / 100)
    quiet, soft, clear = bytes([10]), bytes([50]), bytes([90])
    short = [clear] * (loop.OVER_FRAMES - 1)
    rare = [clear, *[soft] * 7] * 5  # an echo that is clear now and then
    for frame in [*short, quiet, *short, quiet, *[soft] * 100, *rare, quiet, *[quiet] * 20]:
        assert not listener.overhear(frame)
    assert not listener.any_speech
    speech = [soft, soft, clear, clear, soft, clear, clear]
    assert [listener.overhear(frame) for frame in speech] == [False] * 6 + [True]
    assert len(listener.over) == len(speech)  # it began with the soft sound
    stretch = next(filter(None, (listener.feed(bytes([0])) for _ in range(20))))
    assert stretch.rstrip(b"\0") == quiet * frames(loop.LEAD) + b"".join(speech)


def test_an_interruption_begins_with_the_first_sound_of_the_voice() -> None:
    def frame(loudness: int) -> bytes:
        return struct.pack("<h", -loudness) * loop.FRAME

    def begin(*before: int) -> float:
        listener = Listener(lambda sound: float(sound == frame(1000)))
        heard = [listener.overhear(frame(loudness)) for loudness in [*before, *[1000] * 4]]
        assert heard[-1] and not any(heard[:-1])
        return listener.over_seconds() / loop.FRAME_SECONDS

    assert begin() == begin(500, 500, 50) == 4  # not what was there before a silence
    assert begin(0, 0, 100, 400) == 6
    assert begin(*[400] * 50) == 4 + frames(loop.LEAD)


def test_the_sign_before_the_question_comes_by_itself() -> None:
    async def collect(*pieces: str) -> list[str]:
        async def stream() -> AsyncIterator[str | Reply]:
            for piece in pieces:
                yield piece

        return [sentence async for sentence in loop.sentences(stream())]

    whole = ["I see.", "|", "Tell me why."]
    assert asyncio.run(collect("I see. | Tell me why.")) == whole
    assert asyncio.run(collect("I see", ".", " ", "|", " Tell", " me why.")) == whole
    assert asyncio.run(collect("I see |Tell me why.")) == ["I see", "|", "Tell me why."]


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


def recorded(sound: bytes) -> bytes:
    """A frame as the page sends it. All of them arrive at once, long after ``RECORDED``."""
    return struct.pack("<d", RECORDED) + sound


PAUSE = [QUIET] * frames(1.0)


class FakePage:
    """Plays each sentence at once and speaks the scripted turns when it is listening.

    ``over`` has what the person says over a sentence, by its text. Then it is not over by itself.
    """

    def __init__(
        self,
        turns: list[list[bytes]],
        over: dict[bytes, list[bytes]] | None = None,
        at_end: tuple[bytes, ...] = (LOUD, *PAUSE),  # too short to interrupt
    ) -> None:
        self._at_end = at_end
        self._turns = iter(turns)
        self._over = over or {}
        self._cut = 0  # the number of the sentence that is talked over
        self._out: asyncio.Queue[bytes | str | None] = asyncio.Queue()
        self.shown: list[dict[str, str]] = []
        self.sounds: list[bytes] = []

    async def send(self, message: str | bytes) -> None:
        if isinstance(message, bytes):
            self.sounds.append(message)
            self._out.put_nowait(json.dumps({"starts_at": PLAYED + len(self.sounds)}))
            for frame in self._over.get(message, []):
                self._cut = len(self.sounds)
                self._out.put_nowait(recorded(frame))
            return
        self.shown.append(json.loads(message))
        state = self.shown[-1].get("state")
        if state == "stop":
            stopped_at = PLAYED + (self._cut or len(self.sounds)) + 0.5
            self._out.put_nowait(json.dumps({"stopped_at": stopped_at}))
        elif state == "end" and not self._cut:
            for frame in self._at_end:
                self._out.put_nowait(recorded(frame))
            self._out.put_nowait(json.dumps({"played": True}))
        elif state == "listening" and self._cut:
            self._cut = 0  # the person is speaking already
        elif state == "listening":
            for spoken in next(self._turns, [None]):
                self._out.put_nowait(spoken and recorded(spoken))

    async def __aiter__(self) -> AsyncIterator[bytes | str]:
        while (message := await self._out.get()) is not None:
            yield message


def talk(page: FakePage, client: ModelClient, transcribe: Callable[[bytes], str]) -> list[Turn]:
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


SHORT_PAUSE = [QUIET] * frames(0.4)


def test_a_conversation() -> None:
    noise = [LOUD, *PAUSE]
    answer = [*[LOUD] * 30, *SHORT_PAUSE, *[LOUD] * 40, *PAUSE]
    page = FakePage([noise, answer])
    client = FakeModelClient({"interviewer": [["I see. ", "| Tell me ", "why."]]})
    words = {1: "", 30: "It is a cache.", 40: "It saves time."}
    turns = talk(page, client, lambda sound: words[sound.count(LOUD)])
    assert client.prompts == [("interviewer", "It is a cache. It saves time.")]
    assert page.sounds == [loop.GREETING.encode(), b"I see.", b"Tell me why."]
    assert [message for message in page.shown if "state" not in message] == [
        {"interviewer": loop.GREETING},
        {"you": "It is a cache. It saves time."},
        {"interviewer": "I see."},
        {"interviewer": "Tell me why."},
    ]
    greeting, turn = turns
    assert not greeting.interrupted and not turn.interrupted and not greeting.wordless
    assert turn.texts == ["I see.", "Tell me why."]
    # The time the sound was on its way counts, though the frames were processed in no time.
    first_sound = PLAYED + 2 - RECORDED  # the greeting was the first sentence that was played
    assert turn.stages[-1] == sum(turn.stages[:-1]) == first_sound
    assert turn.stages[-2] > first_sound - 1  # nearly all of it is transport
    assert turn.question == first_sound + 1


def test_the_person_interrupts_the_interviewer() -> None:
    over = {b"Tell me why.": [*[LOUD] * 40, *PAUSE]}
    page = FakePage([[LOUD] * 30 + PAUSE], over)
    # Claude is still writing when it is interrupted.
    script = [["I see. | Tell me why. ", *["And more. "] * 200], ["Sure. | What else?"]]
    client = FakeModelClient({"interviewer": script})
    words = {30: "It is a cache.", 40: "Wait."}
    greeting, cut, last = talk(page, client, lambda sound: words[sound.count(LOUD)])
    assert client.prompts[1][1] == (
        "[I interrupted you. I heard: I see. the beginning of: Tell me why.] Wait."
    )
    assert page.sounds[-2:] == [b"Sure.", b"What else?"]
    assert len(page.sounds) < 10  # the rest was not spoken
    assert (greeting.interrupted, cut.interrupted, last.interrupted) == (False, True, False)
    assert cut.starts == [PLAYED + 2, PLAYED + 3] and cut.question
    began = RECORDED - loop.OVER_FRAMES * loop.FRAME_SECONDS
    assert cut.silent and cut.silent > PLAYED + 3 - began
    assert not cut.wordless
    assert last.captured == RECORDED  # the interruption is the next turn
    assert any("interrupted" in message for message in page.shown)


def test_claude_is_stopped_while_it_writes_and_before_the_page_answers() -> None:
    class SlowPage(FakePage):
        async def send(self, message: str | bytes) -> None:
            if message == json.dumps({"state": "stop"}):
                await interrupted.wait()  # else it never answers
            await super().send(message)

    class Session:
        async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
            prompts.append(prompt)
            yield "Tell me why. " if len(prompts) == 1 else "Fine."
            if len(prompts) == 1:
                yield "And "
                await interrupted.wait()  # it would go on writing
            yield Reply("", interrupted=len(prompts) == 1)

        async def interrupt(self) -> None:
            interrupted.set()

    class Client:
        @asynccontextmanager
        async def open_session(self, *args: object, **more: object) -> AsyncIterator[Session]:
            yield Session()

    prompts: list[str] = []
    interrupted = asyncio.Event()
    page = SlowPage([[LOUD] * 30 + PAUSE], {b"Tell me why.": [*[LOUD] * 40, *PAUSE]})
    page_turns = talk(page, Client(), lambda sound: "words")
    assert len(prompts) == 2 and prompts[1].endswith("] words")
    assert page_turns[1].interrupted


def test_speech_that_ends_before_the_interruption_is_noticed_is_measured() -> None:
    began = RECORDED - 2 * loop.FRAME_SECONDS
    client = FakeModelClient({"interviewer": [["Fine."]]})
    page = FakePage([[LOUD] * 30 + PAUSE], at_end=(QUIET, LOUD, LOUD))
    greeting, *_ = talk(page, client, lambda sound: "words")
    assert greeting.silent == PLAYED + 1 + 1 - began  # it lasts 1 s
    assert not greeting.interrupted  # it was heard to its end
    assert client.prompts == [("interviewer", "words")]
    text = loop.report([greeting], "")
    assert "missed in 1 of 1" in text and "Interruptions noticed: 1." in text
    assert "1 of them were noticed only after the speech had ended" in text
    for noise in ([QUIET], [LOUD, *PAUSE]):  # a click, and a noise that Whisper has to judge
        page = FakePage([[*noise, *[LOUD] * 30, *PAUSE]], at_end=(QUIET, LOUD, LOUD))
        client = FakeModelClient({"interviewer": [["Fine."]]})
        greeting, *_ = talk(page, client, lambda sound: "words" if sound.count(LOUD) > 9 else "")
        assert greeting.silent is None


def test_only_sound_that_was_heard_after_the_voice_began_counts() -> None:
    turn = Turn(0.0, starts=[10.0, 11.5], lengths=[1.0, 1.0])
    assert turn.speech_after(10.5, 10.75) == 0.25
    assert turn.speech_after(10.9, 11.25) == pytest.approx(0.1)  # it ended before the stop
    assert turn.speech_after(11.2, 11.4) is None  # between two sentences
    assert turn.speech_after(11.2, 11.75) == pytest.approx(0.55)  # the next one began meanwhile
    assert Turn(0.0).speech_after(5.0, 6.0) is None


def test_a_noise_can_interrupt_the_greeting() -> None:
    page = FakePage([[LOUD] * 30 + PAUSE], {loop.GREETING.encode(): [*[LOUD] * 5, *PAUSE]})
    client = FakeModelClient({"interviewer": [["Fine."]]})
    greeting, _ = talk(page, client, lambda sound: "Yes." if sound.count(LOUD) == 30 else "")
    assert greeting.interrupted and greeting.wordless
    start = f"[I interrupted you. I heard: the beginning of: {loop.GREETING}] "
    assert client.prompts == [("interviewer", start + "Yes.")]


def test_going_on_while_claude_thinks_stops_it_before_it_speaks() -> None:
    more = [LOUD] * 30 + PAUSE + [LOUD] * 40 + PAUSE  # the second part comes after the turn ended
    page = FakePage([more, []])
    client = FakeModelClient({"interviewer": [["Well. "] * 200, ["Fine."]]})
    words = {30: "It is a cache.", 40: "It saves time."}
    _, cut, last = talk(page, client, lambda sound: words[sound.count(LOUD)])
    assert cut.interrupted and cut.silent is None and cut.starts == []
    assert client.prompts[1][1] == "[I went on before you spoke.] It saves time."
    assert last.texts == ["Fine."]
    text = loop.report([cut], "")
    assert "| 1 |" not in text and "T-13, interruption to silence: not measured" in text
    assert "T-11, first sound: not measured" in text and "T-12, question: not measured" in text
    assert "1 of 1 turns are left out of T-11 and T-12" in text
    text = loop.report([Turn(0.0, starts=[1.0]), turn(0.2), cut, turn(0.4, ())], "")
    assert "target 1.5 s: met in the 2 measured turns, not established for all" in text
    assert "3.0 s: missed in the 1 measured turns, not established for all" in text
    assert "1 of 3 turns are left out of T-11 and T-12" in text
    assert "1 of 3 turns are left out of T-12" in text
    assert "1 interruptions came while nothing was being spoken" in text


def test_an_error_of_claude_ends_the_conversation() -> None:
    class Broken(FakeModelClient):
        def next_answer(self, role: str, prompt: str) -> list[str]:
            raise ModelError("no answer")

    page = FakePage([[LOUD, *PAUSE]])
    with pytest.raises(ModelError, match="no answer"):
        talk(page, Broken({}), lambda sound: "words")
    assert page.shown[-1] == {"error": "no answer"}


def test_an_empty_answer_is_shown_as_an_error() -> None:
    page = FakePage([[LOUD, *PAUSE]])
    with pytest.raises(ModelError, match="empty answer"):
        talk(page, FakeModelClient({"interviewer": [[]]}), lambda sound: "words")
    assert page.shown[-1] == {"error": "Claude gave an empty answer"}


def turn(claude: float, marks: tuple[int, ...] = (1,), question: str = "Why?") -> Turn:
    """First sound 1 + claude seconds after the speech; the second sentence comes 0.5 s late."""
    begin, page = 10.0, 500.0
    return Turn(
        spoke=begin,
        captured=page,
        ended=begin + 0.7,
        heard=begin + 0.75,
        written=begin + 0.75 + claude,
        voiced=begin + 0.95 + claude,
        texts=["I see.", question],
        work=[0.2, 1.0],
        lengths=[1.0, 2.0],
        starts=[page + 1 + claude, page + 2.5 + claude],
        marks=list(marks),
    )


def test_the_report_has_the_stages_and_the_targets() -> None:
    text = loop.report([turn(0.4), turn(0.2), turn(1.0)], "--threads 4")
    assert "| 1 | 0.70 | 0.05 | 0.40 | 0.20 | 0.05 | 1.40 | 2.90 | 0.40 | 0.50 |" in text
    assert "| Median | 0.70 | 0.05 | 0.40 | 0.20 | 0.05 | 1.40 | 2.90 | 0.40 | 0.50 |" in text
    assert "T-11, first sound: median 1.40 s, target 1.5 s: met" in text
    assert "T-12, question: median 2.90 s and p90 3.38 s, targets 2.0 s and 3.0 s: missed" in text
    assert "Options: --threads 4. Full speed: yes" in text
    assert "left out" not in text


def test_the_report_has_the_interruptions() -> None:
    def cut(seconds: float | None, wordless: bool = False) -> Turn:
        done = turn(0.4)
        done.interrupted, done.silent, done.wordless = True, seconds, wordless
        return done

    greeting = Turn(0.0, starts=[1.0], interrupted=True, silent=0.1)
    text = loop.report([greeting, cut(0.2), turn(0.2)], "")
    assert "| 2 |" in text and "| 3 |" not in text  # the greeting is no turn
    assert "T-13, interruption to silence: median 0.15 s, slowest 0.20 s, target 0.3 s: " in text
    assert "met in all 2" in text and "in seconds: 0.10, 0.20" in text
    assert "no words" not in text and "nothing was" not in text
    text = loop.report([cut(0.2), cut(0.4), cut(None, wordless=True)], "")
    assert "slowest 0.40 s, target 0.3 s: missed in 1 of 2" in text
    assert "1 interruptions came while nothing was being spoken" in text
    assert "1 interruptions had no words" in text


@pytest.mark.parametrize("marks", [(), (0, 1), (2,)])
def test_a_question_that_is_not_marked_once_is_not_measured(marks: tuple[int, ...]) -> None:
    """Also with a question mark in the reaction, and when nothing follows the sign."""
    unclear = turn(0.4, marks)
    unclear.texts = ["Really?", "Tell me how the cache expires."]
    text = loop.report([unclear], "", full_speed=False)
    assert "| 1.40 | - | 0.40 |" in text
    assert "T-11, first sound: median 1.40 s, target 1.5 s: met" in text
    assert "T-12, question: not measured" in text
    assert "1 of 1 turns are left out of T-12" in text
    assert "Full speed: no" in text
    fast = turn(0.4)
    fast.starts[1] = fast.captured + 1.5
    text = loop.report([unclear, fast], "")
    assert "T-12, question: median 1.50 s and p90 1.50 s" in text
    assert "3.0 s: met in the 1 measured turns, not established for all" in text
    assert "1 of 2 turns are left out" in text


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
            conversation._turn_done(turn(0.4, question="What is the secret?"))
        conversation._turn_done(Turn(0.0, texts=["secret"], interrupted=True, silent=0.21))

    monkeypatch.setattr(slowdown, "set_full_speed", full_speed.append)
    monkeypatch.setattr(loop, "load_speech", load_speech)
    monkeypatch.setattr(loop, "load_vad", lambda: lambda: hear)
    monkeypatch.setattr(loop, "serve", serve)
    data = tmp_path / "ai-interviewer-data"
    (data / "voice").mkdir(parents=True)
    assert loop.main(["--threads", "4"]) == 0
    assert (settings, full_speed) == ([4], [True])
    (file,) = (data / "voice").glob("loop-*.md")
    text = file.read_text(encoding="utf-8")
    assert text in capsys.readouterr().out
    assert "Options: --threads 4. Full speed: yes" in text and "| 2 |" in text
    log = (data / "logs" / "interviewer.log").read_text(encoding="utf-8")
    assert log.count('"voice.turn"') == 2 and '"claude": 0.4' in log
    assert "in seconds: 0.21" in text
    assert "secret" not in text + log


def test_a_late_interruption_of_the_greeting_is_saved_and_logged_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    async def serve(client: object, make: Callable[[Any], Conversation]) -> None:
        page = FakePage([[LOUD] * 30 + PAUSE], at_end=(QUIET, LOUD, LOUD))
        conversation = make(page)
        running = asyncio.create_task(conversation.run(Silent()))
        receiving = asyncio.create_task(conversation.receive())
        await asyncio.wait_for(asked.wait(), 10)  # and the person presses Stop
        for task in (running, receiving):
            task.cancel()
        await asyncio.wait((running, receiving))

    class Silent(FakeModelClient):
        def __init__(self) -> None:
            super().__init__({"interviewer": [["Fine."]]})

        def next_answer(self, role: str, prompt: str) -> Any:
            asked.set()
            return super().next_answer(role, prompt)

    asked = asyncio.Event()
    speech = (lambda sound: "words"), (lambda sentence: (sentence.encode(), 1.0))
    monkeypatch.setattr(slowdown, "set_full_speed", lambda on: None)
    monkeypatch.setattr(loop, "load_speech", lambda folder, threads: speech)
    monkeypatch.setattr(loop, "load_vad", lambda: lambda: hear)
    monkeypatch.setattr(loop, "serve", serve)
    data = tmp_path / "ai-interviewer-data"
    (data / "voice").mkdir(parents=True)
    assert loop.main([]) == 0
    (file,) = (data / "voice").glob("loop-*.md")
    text = file.read_text(encoding="utf-8")
    assert text in capsys.readouterr().out
    assert "Interruptions noticed: 1." in text and "after the speech had ended" in text
    log = (data / "logs" / "interviewer.log").read_text(encoding="utf-8")
    assert log.count('"voice.interrupted"') == 1 and '"late": true' in log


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


@pytest.mark.parametrize("option", [("--silence", "0.1"), ("--interrupt", "80")])
def test_a_wrong_option_is_refused(option: tuple[str, str]) -> None:
    with pytest.raises(SystemExit):
        loop.main(option)


def test_the_page_speaks_the_same_language() -> None:
    page = (Path(loop.__file__).parent / "loop.html").read_text(encoding="utf-8")
    assert f"new Int16Array({loop.FRAME})" in page
    assert f"sampleRate: {bench.SAMPLE_RATE}" in page
    for name in (
        "starts_at",
        "setFloat64(0, ",
        "played: true",
        'state === "end"',
        'state === "listening"',
        'state === "stop"',
        "{ stopped_at }",
    ):
        assert name in page
