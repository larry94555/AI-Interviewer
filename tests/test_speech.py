"""Speech to text with a fake Whisper, on a recording of a spoken answer."""

import asyncio
import os
import subprocess
import sys
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from interviewer import full_speed, speech
from interviewer.cli import main
from interviewer.speech import SECOND, Heard, Recognizer, SpeechError, Transcription
from interviewer.tree import Claim, LineSource, MainTopic, Topic, TopicTree

# The voice is Kokoro's: three sentences with pauses of about 0.5 and 1.2 s between them.
ANSWER = Path(__file__).parent / "fixtures" / "spoken_answer.wav"
# Where Whisper is, before the tests get a home folder of their own.
MODELS = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
LOUD = b"\x00\x40" * speech.SAMPLE_RATE  # a second


def length(sound: bytes, terms: str = "") -> Heard:
    """Instead of the words, how many tenths of a second were heard."""
    return Heard(str(round(10 * len(sound) / SECOND)), complete=True)


def log_fields(caplog: pytest.LogCaptureFixture, event: str) -> list[dict[str, Any]]:
    return [r.__dict__["fields"] for r in caplog.records if r.getMessage() == event]


@pytest.fixture
def events(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level("INFO", logger="interviewer")
    return caplog


def transcribe(chunks: list[bytes], hear: speech.Hear = length) -> tuple[list[str], Heard]:
    async def run() -> Heard:
        transcription = Transcription(Recognizer(hear), "some terms", shown.append)
        for chunk in chunks:
            transcription.feed(chunk)
            if transcription._work:  # so that the test does not depend on the computer's speed
                await transcription._work
        return await transcription.finish()

    shown: list[str] = []
    return shown, asyncio.run(run())


def test_text_comes_while_the_person_speaks(events: pytest.LogCaptureFixture) -> None:
    sound = speech.read_recording(ANSWER)[: 3 * SECOND + SECOND // 2]
    half = SECOND // 2
    shown, heard = transcribe([sound[at : at + half] for at in range(0, len(sound), half)])
    assert shown == ["10", "20", "30", "35"]  # each second, and what was left at the end
    assert heard == Heard("35", complete=True)
    assert [entry["audio_seconds"] for entry in log_fields(events, "stt.partial")] == [1, 2, 3]
    (final,) = log_fields(events, "stt.final")
    assert final["audio_seconds"] == 3.5 and final["complete"]


def test_nothing_is_heard_twice_and_silence_shows_nothing() -> None:
    calls: list[tuple[int, str]] = []

    def hear(sound: bytes, terms: str) -> Heard:
        calls.append((len(sound), terms))
        return Heard("", complete=True)

    assert transcribe([bytes(SECOND)], hear) == ([], Heard("", complete=True))
    assert calls == [(SECOND, "some terms")]
    assert transcribe([], hear) == ([], Heard("", complete=True))
    assert len(calls) == 1


def test_a_long_answer_is_cut_at_a_pause_and_the_work_does_not_grow() -> None:
    sizes: list[float] = []

    def hear(sound: bytes, terms: str) -> Heard:
        sizes.append(len(sound) / SECOND)
        return length(sound)

    # 40 seconds with a pause of half a second after each 9.5.
    sound = (LOUD * 9 + LOUD[: SECOND // 2] + bytes(SECOND // 2)) * 4
    shown, heard = transcribe(
        [sound[at : at + SECOND] for at in range(0, len(sound), SECOND)], hear
    )
    parts = [int(part) for part in heard.text.split()]
    assert sum(parts) == pytest.approx(400, abs=2)
    assert parts[:3] == pytest.approx([97, 100, 100], abs=3)  # in the middle of the pauses
    assert max(sizes) <= speech.LONGEST
    assert shown[-1] == heard.text


def test_the_pause_in_the_recording_is_found() -> None:
    sound = speech.read_recording(ANSWER)
    cut = speech.quiet_place(sound[: int(speech.LONGEST * SECOND)])
    assert cut % 2 == 0 and cut >= speech.LONGEST * SECOND / 2
    around = memoryview(sound[cut - 1600 : cut + 1600]).cast("h")
    assert max(map(abs, around)) < 100


class SlowWhisper:
    """Works on a stretch of more than a second until ``go_on`` is set."""

    def __init__(self) -> None:
        self.go_on = threading.Event()
        self.at_once = self.most_at_once = 0

    def __call__(self, sound: bytes, terms: str) -> Heard:
        self.at_once += 1
        self.most_at_once = max(self.most_at_once, self.at_once)
        if len(sound) > SECOND:
            self.go_on.wait(30)
        self.at_once -= 1
        return length(sound)


def test_work_that_takes_too_long_is_given_up_and_later_answers_say_that_they_wait(
    monkeypatch: pytest.MonkeyPatch, events: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(speech, "LIMIT", 0.2)
    whisper = SlowWhisper()

    async def run() -> None:
        recognizer = Recognizer(whisper)
        shown: list[str] = []
        first = Transcription(recognizer, "", shown.append)
        first.feed(LOUD)
        while not shown:
            await asyncio.sleep(0.01)
        first.feed(LOUD)
        assert await first.finish() == Heard("10", complete=False)  # what was heard before
        assert len(log_fields(events, "stt.given_up")) == 1
        assert not log_fields(events, "stt.waiting")

        # Whisper still works on the first answer. The next one does not wait longer than it may.
        second = Transcription(recognizer, "", shown.append)
        second.feed(LOUD)
        assert await second.finish() == Heard("", complete=False)
        assert len(log_fields(events, "stt.waiting")) == 1
        assert not log_fields(events, "stt.late")

        # Whisper gets done while the third one waits: its text is complete, and only its own.
        third = Transcription(recognizer, "", shown.append)
        third.feed(LOUD[: SECOND // 2])
        asyncio.get_running_loop().call_later(0.05, whisper.go_on.set)
        assert await third.finish() == Heard("5", complete=True)
        assert shown == ["10", "5"]

    asyncio.run(run())
    assert whisper.most_at_once == 1
    assert len(log_fields(events, "stt.late")) == 1
    finals = [entry["complete"] for entry in log_fields(events, "stt.final")]
    assert finals == [False, False, True]


def test_the_command_tells_the_result_before_it_waits_for_work_that_was_given_up(
    tmp_path: Path,
) -> None:
    """In a Python of its own, because this is about the end of the program."""
    file = write_wav(tmp_path / "a.wav", speech.SAMPLE_RATE, LOUD[: SECOND // 2])
    code = """
import sys, time
from interviewer import cli, speech

def hear(sound, terms):
    time.sleep(1)
    print("Whisper is done")
    return speech.Heard("late", complete=True)

speech.LIMIT = 0.1
cli.load_speech = lambda: speech.Recognizer(hear)
cli.load_vad = lambda: lambda: lambda frame: float(any(frame))
code = cli.main(["transcribe", sys.argv[1], "--pause-ms", "300"])
print("The command is done")
sys.exit(code)
"""
    done = subprocess.run(
        [sys.executable, "-c", code, str(file)], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    *_, told, command, whisper = done.stdout.splitlines()
    assert "Some of the text can be missing" in told
    assert (command, whisper) == ("The command is done", "Whisper is done")


def test_a_failure_is_tried_again_at_the_end_and_then_told() -> None:
    def hear_after(failures: int) -> speech.Hear:
        def hear(sound: bytes, terms: str) -> Heard:
            calls.append(len(sound))
            if len(calls) <= failures:
                raise SpeechError("broken")
            return length(sound)

        calls: list[int] = []
        return hear

    assert transcribe([LOUD] * 3, hear_after(1)) == (["30"], Heard("30", complete=True))
    with pytest.raises(SpeechError, match="broken"):
        transcribe([LOUD] * 3, hear_after(2))


def test_half_a_sample_is_refused() -> None:
    with pytest.raises(ValueError, match="middle of a sample"):
        Transcription(Recognizer(length), "", print).feed(b"\1")


def topic(id_: str, title: str, *claims: str, subtopics: tuple[Topic, ...] = ()) -> MainTopic:
    source = LineSource(file="a.py", first_line=1, last_line=1)
    made = tuple(
        Claim(id=f"{id_}-c{n}", text=text, source=source, difficulty="easy")
        for n, text in enumerate(claims, 1)
    )
    return MainTopic(id=id_, title=title, claims=made, subtopics=subtopics)


def test_the_key_terms_are_the_topics_and_names_from_the_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inner = Topic(
        **topic("A.1", "Priors", "It calls load_tree first.").model_dump(exclude={"importance"})
    )
    tree = TopicTree(
        topics=(
            topic("A", "Scoring", "A TopicTree is made by load_tree.", subtopics=(inner,)),
            topic("B", "Gate", "It has __init__ and a - b _ c."),
        )
    )
    assert speech.key_terms(tree) == "Scoring, Gate, Priors, load_tree, TopicTree"
    monkeypatch.setattr(speech, "MAX_TERMS_CHARS", 15)
    assert speech.key_terms(tree) == "Scoring, Gate"


class FakeWhisper:
    """In place of ``faster_whisper.WhisperModel``."""

    here = True
    works = True
    tokens = 2  # in each of its two segments
    loads: list[bool]  # whether each one may only use what is on the computer
    asked: list[dict[str, Any]]

    def __init__(self, name: str, local_files_only: bool, **options: object) -> None:
        self.loads.append(local_files_only)
        if local_files_only and not self.here:
            raise FileNotFoundError(name)
        if not self.works:
            raise ConnectionError("no network")

    def transcribe(self, samples: Any, **options: Any) -> tuple[Any, None]:
        self.asked.append({"samples": samples, **options})
        if options["initial_prompt"] == "fail":
            raise RuntimeError("no memory")
        return (
            SimpleNamespace(text=text, tokens=[1] * self.tokens) for text in (" One.", " Two.")
        ), None


@pytest.fixture
def whisper(monkeypatch: pytest.MonkeyPatch) -> type[FakeWhisper]:
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=FakeWhisper))
    monkeypatch.setattr(speech, "set_full_speed", lambda on: None)
    monkeypatch.setattr(FakeWhisper, "loads", [], raising=False)
    monkeypatch.setattr(FakeWhisper, "asked", [], raising=False)
    return FakeWhisper


def test_whisper_is_loaded_once_and_warm_and_its_work_is_bounded(
    whisper: type[FakeWhisper], events: pytest.LogCaptureFixture
) -> None:
    hear = speech.load_speech().hear
    assert whisper.loads == [True] and len(whisper.asked) == 1  # it was used once
    assert hear(LOUD * 2, "Queue") == Heard("One. Two.", complete=True)
    asked = whisper.asked[-1]
    assert asked["initial_prompt"] == "Queue" and asked["max_new_tokens"] == 2 * 26
    assert asked["samples"][0] == 0.5 and len(asked["samples"]) == 2 * speech.SAMPLE_RATE
    with pytest.raises(SpeechError, match="no memory"):
        hear(LOUD, "fail")
    assert whisper.loads == [True]
    (load,) = log_fields(events, "stt.load")
    assert load["model"] == "base.en" and not load["download"]


def test_a_text_that_reached_the_limit_of_tokens_is_never_complete(
    whisper: type[FakeWhisper],
    monkeypatch: pytest.MonkeyPatch,
    events: pytest.LogCaptureFixture,
) -> None:
    recognizer = speech.load_speech()
    limit = 18  # for one second
    monkeypatch.setattr(whisper, "tokens", limit - 1)
    assert recognizer.hear(LOUD, "").complete
    monkeypatch.setattr(whisper, "tokens", limit)
    # The text is kept, also when it was made while the person spoke and not at the end.
    assert transcribe([LOUD], recognizer.hear)[1] == Heard("One. Two.", complete=False)
    assert log_fields(events, "stt.capped") == [{"tokens": limit, "audio_seconds": 1}]
    assert not log_fields(events, "stt.final")[-1]["complete"]


def test_one_part_that_is_not_complete_makes_the_answer_so() -> None:
    def hear(sound: bytes, terms: str) -> Heard:
        return Heard(length(sound).text, complete=len(sound) < 10 * SECOND)

    # The first part is cut off after 11 seconds or so, and the rest is short again.
    sound = LOUD * 11 + bytes(SECOND) + LOUD * 4
    _, heard = transcribe([sound], hear)
    assert len(heard.text.split()) == 2 and not heard.complete
    assert transcribe([sound[: 9 * SECOND]], hear)[1].complete


def test_whisper_is_downloaded_only_when_it_is_missing(
    whisper: type[FakeWhisper],
    monkeypatch: pytest.MonkeyPatch,
    events: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(whisper, "here", False)
    speech.load_speech()
    assert whisper.loads == [True, False]
    assert log_fields(events, "stt.load")[0]["download"]
    monkeypatch.setattr(whisper, "works", False)
    with pytest.raises(SpeechError, match=r"download or load Whisper base\.en: no network"):
        speech.load_speech()


def test_speech_works_without_full_speed(
    whisper: type[FakeWhisper],
    monkeypatch: pytest.MonkeyPatch,
    events: pytest.LogCaptureFixture,
) -> None:
    def refuse(on: bool) -> None:
        raise OSError("Windows refused")

    monkeypatch.setattr(speech, "set_full_speed", refuse)
    assert speech.load_speech().hear(LOUD, "").text == "One. Two."
    assert log_fields(events, "stt.full_speed_refused") == [{"error": "Windows refused"}]


def test_full_speed_can_be_switched_on_and_off() -> None:
    full_speed.set_full_speed(True)  # asks Windows, where there is one
    full_speed.set_full_speed(False)


def write_wav(file: Path, rate: int, sound: bytes) -> Path:
    with wave.open(str(file), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(sound)
    return file


def test_the_command_shows_the_text_while_the_recording_plays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("interviewer.cli.load_speech", lambda: Recognizer(length))
    monkeypatch.setattr("interviewer.cli.load_vad", lambda: lambda: lambda frame: float(any(frame)))
    monkeypatch.setenv("INTERVIEWER_TURN_PAUSE_MS", "300")
    tree = tmp_path / "topics.json"
    tree.write_text(TopicTree(topics=(topic("A", "Queues"),)).model_dump_json())
    file = write_wav(tmp_path / "a.wav", speech.SAMPLE_RATE, LOUD + LOUD[: SECOND // 5])
    start = time.perf_counter()
    assert main(["transcribe", str(file), "--tree", str(tree)]) == 0
    assert time.perf_counter() - start >= 1.2  # as long as it was spoken
    out = capsys.readouterr().out
    assert "Key terms: Queues\n" in out and " s  11\n" in out  # whole frames only
    assert " s  Answer 1 is over\n" in out and "missing" not in out
    assert out.endswith(" s later: 15\n")  # with 0.3 s of the silence after it

    late = Heard("cut", complete=False)
    monkeypatch.setattr(Transcription, "finish", lambda self: asyncio.sleep(0, late))
    assert main(["transcribe", str(file)]) == 0
    assert "Some of the text can be missing" in capsys.readouterr().out


@pytest.mark.parametrize(
    "make",
    [
        lambda file: None,
        lambda file: file.write_bytes(b"no sound"),
        lambda file: write_wav(file, 44_100, LOUD),
        lambda file: write_wav(file, speech.SAMPLE_RATE, b""),
    ],
)
def test_a_file_that_cannot_be_used_is_explained(
    make: Callable[[Path], object], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "a.wav"
    make(file)
    assert main(["transcribe", str(file)]) == 1
    err = capsys.readouterr().err
    assert str(file) in err and ("cannot read" in err or "16-bit" in err)


@pytest.mark.manual
def test_whisper_hears_the_recording(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real model, which is downloaded the first time."""
    monkeypatch.setenv("HF_HOME", MODELS)
    shown: list[str] = []
    sound = speech.read_recording(ANSWER)

    async def run() -> Heard:
        transcription = Transcription(speech.load_speech(), "", shown.append)
        async for piece in speech.as_spoken(sound):
            transcription.feed(piece)
        return await transcription.finish()

    heard = asyncio.run(run())
    assert heard.complete and len(shown) > 3
    for words in ("each job from a queue", "main thread", "with a delay", "nullable column"):
        assert words in heard.text.lower()


@pytest.mark.manual
@pytest.mark.parametrize("terms", ["", "Work queue, nullable column, " * 20])
def test_whisper_tells_when_it_was_cut_short(terms: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real model: its limit depends on the key terms, and here they are as many as can be."""
    monkeypatch.setenv("HF_HOME", MODELS)
    recognizer = speech.load_speech()
    sound = speech.read_recording(ANSWER)[: int(speech.LONGEST * SECOND)]
    whole = recognizer.hear(sound, terms)
    assert whole.complete and "scheduler" in whole.text.lower()
    monkeypatch.setattr(speech, "TOKENS", 0)
    cut = recognizer.hear(sound, terms)
    assert not cut.complete and len(cut.text) < len(whole.text)
