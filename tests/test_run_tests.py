import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import run_tests
from run_tests import Recorder

FOUND: dict[str, list[str]] = {"a": [], "b": ["alone"], "c": ["skipif"], "m": ["manual", "alone"]}


def ran(ended: dict[str, str], twice: tuple[str, ...] = ()) -> Recorder:
    recorder = Recorder()
    recorder.ended, recorder.twice = ended, list(twice)
    return recorder


def test_all_tests_of_both_runs_are_counted_together() -> None:
    first = ran({"a": "passed", "c": "skipped"})
    lines, good = run_tests.summary(FOUND, first, ran({"b": "passed"}))
    assert good
    assert lines == [
        "Skipped, cannot run on this computer:",
        "  c",
        "Marked manual, to be run by hand:",
        "  m",
        "4 tests found: 2 passed, 0 failed, 1 skipped, 1 manual, 0 did not run",
    ]


@pytest.mark.parametrize(
    ("first", "second", "problem"),
    [
        (ran({"a": "passed"}), ran({"b": "passed"}), ["DID NOT RUN:", "  c"]),
        (ran({"a": "passed", "c": "failed"}), ran({"b": "passed"}), ["FAILED:", "  c"]),
        (ran({"a": "passed", "c": "passed"}, ("a",)), ran({"b": "passed"}), ["RAN TWICE:", "  a"]),
        # In both runs, a manual test, and one that was not found before.
        *(
            (
                ran({"a": "passed", "c": "passed"}),
                ran({"b": "passed", test: "passed"}),
                ["RAN BUT SHOULD NOT, or not in this run:", f"  {test}"],
            )
            for test in ("a", "m", "new")
        ),
    ],
)
def test_each_test_must_pass_once_where_it_belongs(
    first: Recorder, second: Recorder, problem: list[str]
) -> None:
    lines, good = run_tests.summary(FOUND, first, second)
    assert not good
    assert lines[2:-1] == problem  # after the manual one


def test_a_failure_is_not_hidden_by_the_other_run() -> None:
    first, second = ran({"a": "failed", "c": "passed"}), ran({"a": "passed", "b": "passed"})
    assert lines_of("FAILED:", run_tests.summary(FOUND, first, second)[0]) == ["  a"]


def lines_of(title: str, lines: list[str]) -> list[str]:
    return lines[lines.index(title) + 1 : -1]


def test_no_tests_at_all_is_not_good() -> None:
    assert not run_tests.summary({}, Recorder(), Recorder())[1]


@pytest.mark.parametrize("covered", [0, 2])
def test_without_tests_that_run_alone_only_the_coverage_is_judged(
    covered: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pytest without the name of a test would run them all, also the manual ones."""
    everything = Recorder()
    everything.found = {"a": [], "m": ["manual"]}
    answers = [(0, everything), (0, ran({"a": "passed"}))]
    commands: list[list[str]] = []

    def report(command: list[str]) -> SimpleNamespace:
        commands.append(command)
        return SimpleNamespace(returncode=covered)

    monkeypatch.setattr(run_tests, "run", lambda *_, **__: answers.pop(0))
    monkeypatch.setattr("subprocess.run", report)
    assert run_tests.main() == (1 if covered else 0)
    assert answers == [] and [command[1:] for command in commands] == [["-m", "coverage", "report"]]
    out = capsys.readouterr().out
    assert "2 tests found, 1 of them manual.\nFirst 1 on several cores" in out


def test_a_test_that_begins_twice_is_noticed() -> None:
    recorder = Recorder()
    for when in ("setup", "call", "teardown", "setup"):
        recorder.pytest_runtest_logreport(
            pytest.TestReport("a", ("a", 1, "a"), {}, "passed", None, when)
        )
    assert (recorder.ended, recorder.twice) == ({"a": "passed"}, ["a"])


def test_how_each_test_ended_is_recorded(tmp_path: Path) -> None:
    (tmp_path / "test_some.py").write_text("""
import pytest

@pytest.fixture
def breaks_after():
    yield
    raise AssertionError

@pytest.fixture
def breaks_before():
    raise AssertionError

@pytest.mark.alone
def test_good(): ...
def test_bad(): raise AssertionError
def test_skipped(): pytest.skip("not here")
def test_before(breaks_before): ...
def test_after(breaks_after): ...
""")
    (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers = alone")
    command = [sys.executable, run_tests.__file__, "--record", "tests.json", "-p", "no:xdist"]
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert done.returncode == 1, done.stderr
    found, ended, twice = json.loads((tmp_path / "tests.json").read_text("utf-8"))
    assert found["test_some.py::test_good"] == ["alone"]
    assert twice == []
    assert ended == {
        "test_some.py::test_good": "passed",
        "test_some.py::test_bad": "failed",
        "test_some.py::test_skipped": "skipped",
        "test_some.py::test_before": "failed",
        "test_some.py::test_after": "failed",
    }
