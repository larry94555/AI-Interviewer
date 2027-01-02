import json
import subprocess
import sys
from pathlib import Path

import run_tests

FOUND: dict[str, list[str]] = {"a": [], "b": ["alone"], "c": ["skipif"]}


def test_all_tests_of_both_runs_are_counted_together() -> None:
    lines, good = run_tests.summary(FOUND, [{"a": "passed", "c": "skipped"}, {"b": "passed"}])
    assert good
    assert lines == [
        "Skipped, cannot run on this computer:",
        "  c",
        "3 tests found: 2 passed, 0 failed, 1 skipped, 0 manual, 0 did not run",
    ]


def test_a_test_that_did_not_run_fails_the_check() -> None:
    lines, good = run_tests.summary(FOUND, [{"a": "passed", "c": "passed"}, {}])
    assert not good
    assert lines == [
        "DID NOT RUN:",
        "  b",
        "3 tests found: 2 passed, 0 failed, 0 skipped, 0 manual, 1 did not run",
    ]


def test_failed_and_manual_tests_are_named() -> None:
    found = {"a": [], "b": ["manual"]}
    lines, good = run_tests.summary(found, [{"a": "failed"}, {}])
    assert not good
    assert lines[:4] == ["Marked manual, to be run by hand:", "  b", "FAILED:", "  a"]
    assert run_tests.summary(found, [{"a": "passed"}, {}])[1]
    assert not run_tests.summary({}, [{}, {}])[1]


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
    found, ended = json.loads((tmp_path / "tests.json").read_text("utf-8"))
    assert found["test_some.py::test_good"] == ["alone"]
    assert ended == {
        "test_some.py::test_good": "passed",
        "test_some.py::test_bad": "failed",
        "test_some.py::test_skipped": "skipped",
        "test_some.py::test_before": "failed",
        "test_some.py::test_after": "failed",
    }
