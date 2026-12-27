"""The search for what slows speech down, without speech models, a browser or Claude."""

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import bench
import pytest
import slowdown
from fake_model import FakeModelClient
from slowdown import BOTH, Row

from interviewer.model import ModelError


@pytest.fixture
def full_speed(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """What Windows was asked for, in order."""
    asked: list[bool] = []
    monkeypatch.setattr(slowdown, "set_full_speed", asked.append)
    return asked


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The voice makes 1 second of speech; with 4 threads it is faster."""

    @contextmanager
    def busy(name: str) -> Iterator[bench.Activity]:
        activity = bench.Activity(name)
        monkeypatch.setattr(activity, "check", lambda start, end: f"{name} was busy")
        yield activity

    def load_kokoro(folder: Path, threads: int) -> Any:
        def speak(sentence: str) -> float:
            time.sleep(0 if threads == 4 else 0.002)
            return 1.0

        return speak

    monkeypatch.setattr(bench, "load_clips", lambda folder: [[0.0]] * len(bench.PASSAGES))
    monkeypatch.setattr(bench, "load_whisper", lambda size: lambda clip: "some words")
    monkeypatch.setattr(bench, "load_kokoro", load_kokoro)
    monkeypatch.setattr(bench, "claude_answering", lambda client: busy("Claude"))
    monkeypatch.setattr(bench, "browser_busy", lambda: busy("The tab"))


@pytest.mark.usefixtures("fakes")
def test_each_load_is_measured_by_itself_and_with_the_other(
    full_speed: list[bool], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    slowdown.slowdown(FakeModelClient({}), tmp_path)
    text = (tmp_path / "slowdown.md").read_text(encoding="utf-8")
    assert text in capsys.readouterr().out
    rows = [line.split(" | ")[:2] for line in text.splitlines() if line.startswith("| ")][1:]
    assert rows == [
        ["| alone", "no"],
        ["| Claude", "no"],
        ["| browser", "no"],
        ["| browser", "yes"],
        [f"| {BOTH}", "no"],
        [f"| {BOTH}", "yes"],
        ["| alone, again", "no"],
    ]
    assert full_speed == [False, False, False, True, False, True, False, False]
    assert text.count("was busy") == 7
    assert "with 4 threads and full speed" in text


@pytest.mark.usefixtures("fakes")
def test_windows_decides_again_after_a_failure(
    full_speed: list[bool], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(client: object) -> None:
        raise ModelError("no plan")

    monkeypatch.setattr(bench, "claude_answering", fail)
    with pytest.raises(ModelError):
        slowdown.measure(FakeModelClient({}), tmp_path)
    assert full_speed[-1] is False


def test_the_fastest_voice_under_both_loads_is_named() -> None:
    rows = [
        Row("alone", False, 0.5, (0.1, 0.1), 180.4),
        Row(BOTH, False, 1.5, (1.4, 1.2), None),
        Row(BOTH, True, 0.7, (0.9, 0.6), 95.0),
    ]
    text = slowdown.report(rows, ["- sign"])
    assert "| alone | no | 0.50 s | 0.10 s | 0.10 s | 180% |" in text
    assert f"| {BOTH} | no | 1.50 s | 1.40 s | 1.20 s | - |" in text
    assert "with 4 threads and full speed on" in text
    assert "No setting keeps up" not in text
    assert "No setting keeps up" in slowdown.report(rows[:2], [])


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_windows_gives_the_speed_and_allows_full_speed() -> None:
    slowdown.set_full_speed(True)
    slowdown.set_full_speed(False)
    with slowdown.processor_speed() as speed:
        time.sleep(0.2)
        average = speed()
    assert average is not None and average > 0


def test_a_failure_is_explained(capsys: pytest.CaptureFixture[str]) -> None:
    def fail(error: Exception) -> int:
        def work(client: object, folder: Path) -> None:
            raise error

        return bench.run_script("slowdown", work)

    assert fail(bench.BenchError("no recordings")) == fail(ImportError("no numpy")) == 1
    err = capsys.readouterr().err
    assert "slowdown: no recordings" in err
    assert "no numpy. Run: python -m pip install -r spikes/voice/requirements.txt" in err
