"""The search for what slows speech down, without speech models, a browser or Claude."""

import sys
import threading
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


@pytest.mark.alone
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
    assert text.count("was busy") == 7 * 3  # for each model
    assert "with 4 threads and full speed" in text


@pytest.mark.usefixtures("fakes")
def test_windows_decides_again_after_a_failure(
    full_speed: list[bool], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(client: object) -> None:
        raise ModelError("no plan")

    monkeypatch.setattr(bench, "claude_answering", fail)
    with pytest.raises(ModelError):
        slowdown.slowdown(FakeModelClient({}), tmp_path)
    assert full_speed[-1] is False
    text = (tmp_path / "slowdown.md").read_text(encoding="utf-8")
    assert "| alone | no |" in text  # what was measured before is kept
    assert f"No fastest voice: '{BOTH}' could not be measured." in text


def test_the_fastest_voice_under_both_loads_is_named() -> None:
    rows = [
        Row("alone", False, 0.5, (0.1, 0.1), 180.4),
        Row(BOTH, False, 1.5, (1.4, 1.2), None),
        Row(BOTH, True, 0.7, (0.9, 0.6), 95.0),
    ]
    text = slowdown.report(rows, ["- sign"])
    assert "| alone | no | 0.50 s | 0.10 s | 0.10 s | 180% |" in text
    assert f"| {BOTH} | no | 1.50 s | 1.40 s | 1.20 s | unavailable |" in text
    assert "with 4 threads and full speed on" in text
    assert "No setting keeps up" not in text
    assert "No setting keeps up" in slowdown.report(rows[:2], [])


@pytest.mark.usefixtures("fakes", "full_speed")
@pytest.mark.parametrize(("missing", "counted"), [(1, True), (3, False)])
def test_a_row_is_repeated_when_the_load_was_missing_for_one_model(
    missing: int, counted: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whisper for 6 s without a sign of Claude, though it is busy while Kokoro is measured."""
    clock = [0.0]
    claude = bench.Activity("Claude")

    measured: list[str] = []

    def whisper(*_: object, **__: object) -> list[bench.Run]:
        measured.append("Whisper")
        if len(measured) > 1 + missing:  # the first row, alone, needs no load
            claude.mark()
        clock[0] += 6
        return [bench.Run(6, 5)]

    def kokoro(*_: object, **__: object) -> list[bench.Run]:
        for _second in range(3):
            claude.mark()
            clock[0] += 1
        return [bench.Run(3, 5)]

    @contextmanager
    def busy(client: object) -> Iterator[bench.Activity]:
        yield claude

    monkeypatch.setattr("time.perf_counter", lambda: clock[0])
    monkeypatch.setattr(bench, "time_whisper", whisper)
    monkeypatch.setattr(bench, "time_kokoro", kokoro)
    monkeypatch.setattr(bench, "claude_answering", busy)
    rows: list[Row] = []
    evidence: list[str] = []
    slowdown.measure(FakeModelClient({}), tmp_path, rows, evidence)
    assert ("Claude" in [row.load for row in rows]) == counted
    assert [row.load for row in rows][-1] == "alone, again"
    assert " ".join(evidence).count("Claude was not busy for 6.0 s") == missing


class FakePdh:
    """Windows' counters: 110%, then 130% of the base speed, unless a step fails."""

    def __init__(self, failing: str = "", value_status: int = 0) -> None:
        self._failing = failing
        self._value_status = value_status
        self.calls: list[str] = []
        self.read_twice = threading.Event()

    def __getattr__(self, name: str) -> Any:
        def call(*args: Any) -> int:
            self.calls.append(name)
            count = self.calls.count(name)
            if name == "PdhGetFormattedCounterValue":
                args[3]._obj.status = self._value_status
                args[3]._obj.value = {1: 110.0, 2: 130.0}.get(count, 120.0)
            if name == "PdhCollectQueryData" and count > 3:  # one to begin, then two readings
                self.read_twice.set()
            # 0x800007D6 as a signed number
            return -2147481642 if self._failing in (name, f"{name} {count}") else 0

        return call


@pytest.mark.parametrize("value_status", [0, 1])
def test_the_processor_speed_is_the_average_of_the_readings(value_status: int) -> None:
    pdh = FakePdh(value_status=value_status)
    with slowdown.counted_speed(pdh, every=0.001) as average:
        assert pdh.read_twice.wait(5)
        assert average() == pytest.approx(120, abs=0.1)
    assert pdh.calls[-1] == "PdhCloseQuery"  # nothing is read after it


def test_a_lost_reading_does_not_lose_the_others(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="interviewer")
    pdh = FakePdh("PdhGetFormattedCounterValue 1")
    with slowdown.counted_speed(pdh, every=0.001) as average:
        assert pdh.read_twice.wait(5)
        assert average() is not None
    assert [record.levelname for record in caplog.records] == ["INFO"]


@pytest.mark.parametrize(
    ("pdh", "step"),
    [
        (FakePdh("PdhOpenQueryW"), "open"),
        (FakePdh("PdhAddEnglishCounterW"), "add"),
        (FakePdh("PdhCollectQueryData"), "collect"),
        (FakePdh("PdhGetFormattedCounterValue"), "format"),
        (FakePdh(value_status=0xC0000BBA), "value"),
    ],
)
def test_a_failed_counter_gives_no_speed(
    pdh: FakePdh, step: str, caplog: pytest.LogCaptureFixture
) -> None:
    with slowdown.counted_speed(pdh, every=0.001) as average:
        if step in ("format", "value"):
            assert pdh.read_twice.wait(5)
        assert average() is None
    assert pdh.calls.count("PdhCloseQuery") == (step != "open")
    (record,) = caplog.records
    fields = record.__dict__["fields"]
    assert (record.levelname, fields["step"]) == ("WARNING", step)
    assert fields["status"] == ("0xC0000BBA" if step == "value" else "0x800007D6")


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_windows_gives_the_speed_and_allows_full_speed() -> None:
    slowdown.set_full_speed(True)
    slowdown.set_full_speed(False)
    with slowdown.processor_speed() as speed:
        time.sleep(2.5)  # it is read every second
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
