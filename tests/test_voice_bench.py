"""The voice benchmark without its speech models, a microphone, a browser or Claude."""

import asyncio
import sys
import textwrap
import threading
import time
import urllib.request
import wave
from array import array
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import bench
import pytest
from bench import PASSAGES, SENTENCES, BenchError, Run
from fake_model import FakeModelClient

from interviewer.model import ModelError, Reply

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


class StallingClient:
    """Streams some text, then nothing more until its session is closed."""

    def __init__(self, pieces: int, closes: bool = True) -> None:
        self.pieces = pieces
        self.closes = closes
        self.closed = threading.Event()

    @asynccontextmanager
    async def open_session(
        self, role: str, system_prompt: str, schema: dict[str, Any] | None = None
    ) -> AsyncIterator["StallingClient"]:
        try:
            yield self
        finally:
            if not self.closes:
                await asyncio.sleep(0.5)  # longer than the test waits
            self.closed.set()

    async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        for _ in range(self.pieces):
            yield "word "
        await asyncio.Event().wait()

    async def interrupt(self) -> None: ...


def test_claude_streams_during_the_block() -> None:
    client = FakeModelClient({"interviewer": [["word "] * 100_000]})
    with bench.claude_answering(client) as activity:
        start = time.perf_counter()
        time.sleep(0.05)
        assert "longest pause 0.0 s" in activity.check(start, time.perf_counter())
    assert client.prompts == [("interviewer", bench.LOAD_PROMPT)]


def test_a_load_that_never_started_is_an_error() -> None:
    entered = False
    with pytest.raises(ModelError, match="no load"):
        with bench.claude_answering(FakeModelClient({"interviewer": [[]]})):
            entered = True
    assert not entered


def test_a_load_that_stopped_early_gives_its_reason() -> None:
    client = FakeModelClient({"interviewer": [["some text"], []]})
    with pytest.raises(ModelError, match="no load"):
        with bench.claude_answering(client) as activity:
            time.sleep(0.05)
            start = time.perf_counter()
            activity.check(start, start + 1)


def test_a_stall_before_the_first_text_ends_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "START_SECONDS", 0.05)
    client = StallingClient(pieces=0)
    with pytest.raises(BenchError, match="Claude wrote nothing"):
        with bench.claude_answering(client):
            pytest.fail("measured without load")
    assert client.closed.is_set()


def test_a_stall_after_the_first_text_is_noticed_and_stopped() -> None:
    client = StallingClient(pieces=1)
    with pytest.raises(BenchError, match="Claude was not busy"):
        with bench.claude_answering(client) as activity:
            start = time.perf_counter()
            activity.check(start, start + 1)
    assert client.closed.is_set()


def test_a_session_that_does_not_close_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "STOP_SECONDS", 0.05)
    client = StallingClient(pieces=1, closes=False)
    with pytest.raises(BenchError, match="did not stop"):
        with bench.claude_answering(client):
            pass
    assert client.closed.wait(5)


@pytest.mark.parametrize(
    ("moments", "good"),
    [([], False), ([5, 14], True), ([1, 12], False), ([12], False), ([2], False)],
)
def test_activity_needs_signs_without_a_long_pause(
    moments: list[float], good: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    activity = bench.Activity("Claude")
    for moment in moments:
        monkeypatch.setattr("time.perf_counter", lambda moment=moment: moment)
        activity.mark()
    if good:
        assert activity.check(0, 20) == "Claude 2 times, longest pause 9.0 s"
    else:
        with pytest.raises(BenchError, match="Claude was not busy"):
            activity.check(0, 20)


def test_a_browser_tab_that_reports_nothing_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "MAX_PAUSE", 0.05)
    monkeypatch.setattr(bench, "PAGE_STOP_SECONDS", 0.05)
    monkeypatch.setattr("webbrowser.open", lambda url: False)
    monkeypatch.setattr("builtins.input", lambda _: "")
    with pytest.raises(BenchError, match="does not report moving text"):
        with bench.browser_busy():
            pytest.fail("measured without a browser")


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


def fake_tab(stopped: threading.Event, confirms: bool = True) -> Callable[[str], None]:
    """Opens a page that does as load.html: it reports until it is told to stop, and says so."""

    def browser(url: str) -> None:
        with urllib.request.urlopen(url) as page:
            text = page.read()
        assert b'fetch("/busy", { method: "POST" })' in text
        assert b'fetch("/stop")' in text and b'fetch("/stopped", { method: "POST" })' in text

        def report() -> None:
            with suppress(OSError):  # the benchmark has ended
                while not stopped.wait(0.001):
                    urllib.request.urlopen(url + "busy", data=b"").close()

        def wait_for_stop() -> None:
            with suppress(OSError):
                urllib.request.urlopen(url + "stop").close()
                stopped.set()
                if confirms:
                    urllib.request.urlopen(url + "stopped", data=b"").close()

        for work in (report, wait_for_stop):
            threading.Thread(target=work, daemon=True).start()

    return browser


@pytest.mark.parametrize("fails", [False, True])
def test_the_browser_tab_has_stopped_after_the_block(
    fails: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    tab_stopped = threading.Event()
    monkeypatch.setattr("webbrowser.open", fake_tab(tab_stopped))
    monkeypatch.setattr("builtins.input", lambda _: "")
    with suppress(ModelError):
        with bench.browser_busy():
            assert not tab_stopped.is_set()
            if fails:
                raise ModelError("no plan")
    assert tab_stopped.is_set()


def test_a_browser_tab_that_does_not_stop_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "PAGE_STOP_SECONDS", 0.05)
    monkeypatch.setattr("webbrowser.open", fake_tab(threading.Event(), confirms=False))
    monkeypatch.setattr("builtins.input", lambda _: "")
    with pytest.raises(BenchError, match="did not say that it stopped"):
        with bench.browser_busy():
            pass


@pytest.fixture
def fake_models(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """Speech models that know the passages; base.en gets the first word of each one wrong."""
    clips = [[0.0] * (number + 1) for number in range(len(PASSAGES))]

    class WhisperModel:
        def __init__(self, size: str, **_: object) -> None:
            self.size = size

        def transcribe(self, clip: list[float], **_: object) -> tuple[list[Any], None]:
            text = PASSAGES[len(clip) - 1]
            if self.size == "base.en":
                text = "Wrong " + text.split(" ", 1)[1]
            time.sleep(0.002)  # time for the load to show itself
            return [SimpleNamespace(text=f" {text}")], None

    class Kokoro:
        def __init__(self, *files: str) -> None:
            assert all(Path(file).read_bytes() == b"model" for file in files)

        def create(self, sentence: str, voice: str) -> tuple[list[float], int]:
            assert sentence in SENTENCES
            time.sleep(0.002)
            return [0.0] * 24_000, 24_000

    def decode_audio(file: str, sampling_rate: int) -> list[float]:
        return clips[int(Path(file).stem) - 1]

    whisper = SimpleNamespace(WhisperModel=WhisperModel, decode_audio=decode_audio)
    monkeypatch.setitem(sys.modules, "faster_whisper", whisper)
    monkeypatch.setitem(sys.modules, "kokoro_onnx", SimpleNamespace(Kokoro=Kokoro))
    monkeypatch.setattr(
        "urllib.request.urlretrieve", lambda url, file: Path(file).write_bytes(b"model")
    )
    stop = threading.Event()
    monkeypatch.setattr("webbrowser.open", fake_tab(stop))
    monkeypatch.setattr("builtins.input", lambda _: "")

    class EndlessClient(FakeModelClient):
        def next_answer(self, role: str, prompt: str) -> list[str]:
            return ["word "] * 100_000

    monkeypatch.setattr(bench, "AgentSdkClient", lambda models: EndlessClient({}))
    folder = tmp_path / "ai-interviewer-data" / "voice"
    (folder / "recordings").mkdir(parents=True)
    for number in range(1, len(PASSAGES) + 1):
        (folder / "recordings" / f"{number:02}.wav").touch()
    yield folder
    stop.set()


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
    assert report.count("longest pause") == 6  # Claude and the browser, for each model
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
