"""Speech to text with a fake Whisper, on a recording of a spoken answer."""

import asyncio
import os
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
from interviewer.speech import SECOND, Heard, SpeechError, Transcription
from interviewer.tree import Claim, LineSource, MainTopic, Topic, TopicTree

# The voice is Kokoro's: three sentences with pauses of about 0.5 and 1.2 s between them.
ANSWER = Path(__file__).parent / "fixtures" / "spoken_answer.wav"
# Where Whisper is, before the tests get a home folder of their own.
MODELS = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
LOUD = b"\x00\x40" * speech.SAMPLE_RATE  # a second


def length(sound: bytes, terms: str = "") -> str:
    """Instead of the words, how many tenths of a second were heard."""
    return str(round(10 * len(sound) / SECOND))


def log_fields(caplog: pytest.LogCaptureFixture, event: str) -> list[dict[str, Any]]:
    return [r.__dict__["fields"] for r in caplog.records if r.getMessage() == event]


@pytest.fixture
def events(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level("INFO", logger="interviewer")
    return caplog


def transcribe(chunks: list[bytes], hear: speech.Hear = length) -> tuple[list[str], Heard]:
    async def run() -> Heard:
        transcription = Transcription(hear, "some terms", shown.append)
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

    def hear(sound: bytes, terms: str) -> str:
        calls.append((len(sound), terms))
        return ""

    assert transcribe([bytes(SECOND)], hear) == ([], Heard("", complete=True))
    assert calls == [(SECOND, "some terms")]
    assert transcribe([], hear) == ([], Heard("", complete=True))
    assert len(calls) == 1


def test_a_long_answer_is_cut_at_a_pause_and_the_work_does_not_grow() -> None:
    sizes: list[float] = []

    def hear(sound: bytes, terms: str) -> str:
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


def test_whisper_may_only_take_so_long(
    monkeypatch: pytest.MonkeyPatch, events: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(speech, "LIMIT", 0.1)
    go_on = threading.Event()

    def hear(sound: bytes, terms: str) -> str:
        if len(sound) > SECOND:
            go_on.wait(5)
        return length(sound)

    async def run() -> Heard:
        transcription = Transcription(hear, "", shown.append)
        transcription.feed(LOUD)
        await asyncio.sleep(0.05)
        transcription.feed(LOUD)
        start = time.perf_counter()
        heard = await transcription.finish()
        assert time.perf_counter() - start < 2
        go_on.set()
        return heard

    shown: list[str] = []
    assert asyncio.run(run()) == Heard("10", complete=False)  # what was heard before is kept
    assert shown == ["10"]
    (final,) = log_fields(events, "stt.final")
    assert not final["complete"]


def test_a_failure_is_tried_again_at_the_end_and_then_told() -> None:
    def hear_after(failures: int) -> speech.Hear:
        def hear(sound: bytes, terms: str) -> str:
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
        Transcription(length, "", print).feed(b"\1")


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
        return (SimpleNamespace(text=text) for text in (" One.", " Two.")), None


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
    hear = speech.load_speech()
    assert whisper.loads == [True] and len(whisper.asked) == 1  # it was used once
    assert hear(LOUD * 2, "Queue") == "One. Two."
    asked = whisper.asked[-1]
    assert asked["initial_prompt"] == "Queue" and asked["max_new_tokens"] == 26
    assert asked["samples"][0] == 0.5 and len(asked["samples"]) == 2 * speech.SAMPLE_RATE
    with pytest.raises(SpeechError, match="no memory"):
        hear(LOUD, "fail")
    assert whisper.loads == [True]
    (load,) = log_fields(events, "stt.load")
    assert load["model"] == "base.en" and not load["download"]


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
    assert speech.load_speech()(LOUD, "") == "One. Two."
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
    monkeypatch.setattr("interviewer.cli.load_speech", lambda: length)
    tree = tmp_path / "topics.json"
    tree.write_text(TopicTree(topics=(topic("A", "Queues"),)).model_dump_json())
    file = write_wav(tmp_path / "a.wav", speech.SAMPLE_RATE, LOUD + LOUD[: SECOND // 5])
    start = time.perf_counter()
    assert main(["transcribe", str(file), "--tree", str(tree)]) == 0
    assert time.perf_counter() - start >= 1.2  # as long as it was spoken
    out = capsys.readouterr().out
    assert "Key terms: Queues\n" in out and " s  10\n" in out
    assert "after the end: 12\n" in out and "too long" not in out

    late = Heard("cut", complete=False)
    monkeypatch.setattr(Transcription, "finish", lambda self: asyncio.sleep(0, late))
    assert main(["transcribe", str(file)]) == 0
    assert "Whisper took too long" in capsys.readouterr().out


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
    heard = asyncio.run(speech.play(sound, Transcription(speech.load_speech(), "", shown.append)))
    assert heard.complete and len(shown) > 3
    for words in ("each job from a queue", "main thread", "with a delay", "nullable column"):
        assert words in heard.text.lower()
