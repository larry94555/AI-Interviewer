"""The voice benchmark without its speech models, a microphone, a browser or Claude."""

import sys
import textwrap
import time
import wave
from array import array
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import bench
import pytest
from bench import PASSAGES, SENTENCES, BenchError, Run
from fake_model import FakeModelClient

from interviewer.model import ModelError

LOUD = array("h", [5_000, -5_000] * bench.SAMPLE_RATE).tobytes()  # 2 seconds
QUIET = bytes(len(LOUD))


@pytest.mark.parametrize(
    ("expected", "heard", "errors"),
    [
        ("The cache, first.", "the cache first", 0),
        ("it\N{RIGHT SINGLE QUOTATION MARK}s a well-known queue", "It's a well known queue.", 0),
        ("the cache is first", "the cash is first", 1),
        ("the cache is first", "cache is the first", 2),
        ("the cache", "", 2),
        ("the cache", "so the cache then", 2),
    ],
)
def test_word_errors(expected: str, heard: str, errors: int) -> None:
    assert bench.word_errors(bench.words(expected), bench.words(heard)) == errors


@pytest.mark.parametrize(
    ("small", "base", "size", "reason"),
    [
        ((0.9, 2), (0.4, 8), "small.en", "the most accurate"),
        ((0.9, 2), (0.4, 3), "base.en", "about as accurate"),
        ((1.5, 2), (0.4, 8), "base.en", "small.en makes fewer errors but is too slow"),
        ((3.0, 2), (1.5, 8), "base.en", "no size is within 1.0 s"),
    ],
)
def test_choice_of_size(
    small: tuple[float, int], base: tuple[float, int], size: str, reason: str
) -> None:
    runs = {
        name: [Run(seconds, 5, errors, 100)]
        for name, (seconds, errors) in (("small.en", small), ("base.en", base))
    }
    chosen, why = bench.choose_size(runs)
    assert chosen == size
    assert reason in why


def test_claude_streams_during_the_block_and_is_then_interrupted() -> None:
    client = FakeModelClient({"interviewer": [["word "] * 100_000]})
    with bench.claude_answering(client):
        time.sleep(0.01)
    assert client.prompts == [("interviewer", bench.LOAD_PROMPT)]


def test_a_load_that_never_started_is_an_error() -> None:
    entered = False
    with pytest.raises(ModelError, match="no load"):
        with bench.claude_answering(FakeModelClient({"interviewer": [[]]})):
            entered = True
    assert not entered


def test_a_load_that_stopped_early_is_an_error() -> None:
    client = FakeModelClient({"interviewer": [["some text"], []]})
    with pytest.raises(ModelError, match="no load"):
        with bench.claude_answering(client):
            time.sleep(0.2)


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Give what the user types at each prompt, and what the microphone hears each time."""

    def script(typed: list[str], sounds: list[bytes]) -> None:
        lines, heard = iter(typed), iter(sounds)

        class Stream:
            def __init__(self, callback: Callable[..., None], **_: object) -> None:
                callback(next(heard), 0, None, None)

            def __enter__(self) -> None: ...

            def __exit__(self, *_: object) -> None: ...

        fake = SimpleNamespace(RawInputStream=Stream, PortAudioError=OSError)
        monkeypatch.setitem(sys.modules, "sounddevice", fake)
        monkeypatch.setattr("builtins.input", lambda _: next(lines))

    return script


def test_record_asks_again_until_a_recording_is_good(
    tmp_path: Path, answers: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "recordings"
    folder.mkdir()
    for number in range(3, len(PASSAGES) + 1):
        (folder / f"{number:02}.wav").write_bytes(b"earlier")
    # Passage 1: too short, silent, read again on request, kept. Passage 2: kept.
    typed = ["", "", "", "", "", "", "r", "", "", "", "", "", ""]
    answers(typed, [LOUD[:100], QUIET, LOUD, LOUD, LOUD])
    bench.record(folder, again=False)
    out = capsys.readouterr().out
    assert out.count("too short") == out.count("almost silent") == 1
    assert out.count("already recorded") == len(PASSAGES) - 2
    shown = f"Read this aloud:\n{bench.RULER}\n{textwrap.fill(PASSAGES[1], 72)}\n{bench.RULER}\n"
    assert out.count(shown) == 1
    with wave.open(str(folder / "01.wav")) as sound:
        assert (sound.getframerate(), sound.getnchannels()) == (16_000, 1)
        assert sound.readframes(sound.getnframes()) == LOUD
    assert (folder / "03.wav").read_bytes() == b"earlier"


def test_no_microphone_is_an_error(
    tmp_path: Path, answers: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    answers([""], [])

    def refuse(**_: object) -> None:
        raise OSError("no device")

    monkeypatch.setattr(sys.modules["sounddevice"], "RawInputStream", refuse)
    with pytest.raises(BenchError, match="microphone: no device"):
        bench.record(tmp_path, again=True)


@pytest.fixture
def fake_models(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Speech models that know the passages; base.en gets the first word of each one wrong."""
    clips = [[0.0] * (number + 1) for number in range(len(PASSAGES))]

    class WhisperModel:
        def __init__(self, size: str, **_: object) -> None:
            self.size = size

        def transcribe(self, clip: list[float], **_: object) -> tuple[list[Any], None]:
            text = PASSAGES[len(clip) - 1]
            if self.size == "base.en":
                text = "Wrong " + text.split(" ", 1)[1]
            return [SimpleNamespace(text=f" {text}")], None

    class Kokoro:
        def __init__(self, *files: str) -> None:
            assert all(Path(file).read_bytes() == b"model" for file in files)

        def create(self, sentence: str, voice: str) -> tuple[list[float], int]:
            assert sentence in SENTENCES
            return [0.0] * 24_000, 24_000

    def decode_audio(file: str, sampling_rate: int) -> list[float]:
        return clips[int(Path(file).stem) - 1]

    whisper = SimpleNamespace(WhisperModel=WhisperModel, decode_audio=decode_audio)
    monkeypatch.setitem(sys.modules, "faster_whisper", whisper)
    monkeypatch.setitem(sys.modules, "kokoro_onnx", SimpleNamespace(Kokoro=Kokoro))
    monkeypatch.setattr(
        "urllib.request.urlretrieve", lambda url, file: Path(file).write_bytes(b"model")
    )
    monkeypatch.setattr("webbrowser.open", lambda url: None)
    monkeypatch.setattr("builtins.input", lambda _: "")

    class EndlessClient(FakeModelClient):
        def next_answer(self, role: str, prompt: str) -> list[str]:
            return ["word "] * 1000

    monkeypatch.setattr(bench, "AgentSdkClient", lambda models: EndlessClient({}))
    folder = tmp_path / "ai-interviewer-data" / "voice"
    (folder / "recordings").mkdir(parents=True)
    for number in range(1, len(PASSAGES) + 1):
        (folder / "recordings" / f"{number:02}.wav").touch()
    return folder


def test_run_prints_and_saves_the_table(
    fake_models: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert bench.main(["run"]) == 0
    report = (fake_models / "bench.md").read_text(encoding="utf-8")
    assert report in capsys.readouterr().out
    rows = [line.split(" | ") for line in report.splitlines() if line.startswith("| ")][1:]
    assert [row[0] for row in rows] == [
        f"| {name}" for name in ("small.en", "base.en", "Kokoro") for _ in range(2)
    ]
    total = sum(len(bench.words(passage)) for passage in PASSAGES)
    wrong = f"{100 * len(PASSAGES) / total:.1f}% |"
    assert [row[-1] for row in rows] == ["0.0% |"] * 2 + [wrong] * 2 + ["- |"] * 2
    assert "Whisper size: **small.en** (the most accurate" in report
    assert report.count("- base.en, passage") == len(PASSAGES)
    log = (fake_models.parent / "logs" / "interviewer.log").read_text(encoding="utf-8")
    assert "voice.bench.start" in log and "voice.bench.end" in log
    assert "scheduler" not in log  # nothing of what was said


def test_missing_recordings_stop_the_run(
    fake_models: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (fake_models / "recordings" / "02.wav").unlink()
    assert bench.main(["run"]) == 1
    assert "1 of 10 recordings are missing" in capsys.readouterr().err


def test_a_failed_download_leaves_no_model_file(
    fake_models: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(url: str, file: Path) -> None:
        file.write_bytes(b"half")
        raise OSError("connection lost")

    monkeypatch.setattr("urllib.request.urlretrieve", fail)
    assert bench.main(["run"]) == 1
    assert "cannot download" in capsys.readouterr().err
    assert not (fake_models / "models" / bench.KOKORO_FILES[0]).exists()


def test_a_whisper_model_that_does_not_load_is_named(
    fake_models: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(size: str, **_: object) -> None:
        raise RuntimeError("no connection")

    monkeypatch.setattr(sys.modules["faster_whisper"], "WhisperModel", fail)
    assert bench.main(["run"]) == 1
    assert "cannot download or load Whisper small.en: no connection" in capsys.readouterr().err


def test_missing_packages_name_the_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    assert bench.main(["record"]) == 1
    assert "pip install -r spikes/voice/requirements.txt" in capsys.readouterr().err
