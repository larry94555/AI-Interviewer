"""Runs every test, and fails if one of them did not run. Part of check.bat.

First come the tests that can share the computer, on several cores at once. Then, one at a time,
those marked "alone". What is found is counted apart from both runs and compared with what ran:
each test must run exactly once, in the run it belongs to, and those marked "manual" never.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

SHARED = ["-m", "not manual and not alone", "-n", "auto", "--maxprocesses", "8"]
SHARED += ["--dist", "worksteal", "--cov", "--cov-report=", "--cov-fail-under=0"]
# Adds its coverage to that of the first run, and judges both together.
ALONE = ["--cov", "--cov-append", "--cov-report=term-missing"]


class Recorder:
    """A pytest plugin that notes the tests that were found, and how each one that ran ended."""

    def __init__(self) -> None:
        self.found: dict[str, list[str]] = {}  # the markers of each test
        self.ended: dict[str, str] = {}
        self.twice: list[str] = []  # those that began more than once
        self._began: set[str] = set()

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        for item in session.items:
            self.found[item.nodeid] = [marker.name for marker in item.iter_markers()]

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when == "setup":
            if report.nodeid in self._began:
                self.twice.append(report.nodeid)
            self._began.add(report.nodeid)
        if report.failed or self.ended.get(report.nodeid, "passed") == "passed":
            self.ended[report.nodeid] = report.outcome


def split(found: dict[str, list[str]]) -> tuple[list[str], list[str], list[str]]:
    """The tests that share the computer, those that run alone, and those for a person to run."""
    manual = [test for test, markers in found.items() if "manual" in markers]
    alone = [test for test, markers in found.items() if "alone" in markers and test not in manual]
    return [test for test in found if test not in {*alone, *manual}], alone, manual


def summary(
    found: dict[str, list[str]], first: Recorder, second: Recorder
) -> tuple[list[str], bool]:
    """What to print, and whether every test ran once, where it belongs, and none failed."""
    shared, alone, manual = split(found)
    missing, wrong, ended = [], [], dict(first.ended)
    for tests, done in ((shared, first), (alone, second)):
        missing += [test for test in tests if test not in done.ended]
        wrong += [test for test in done.ended if test not in tests]
    for test, outcome in second.ended.items():
        if ended.get(test) != "failed":
            ended[test] = outcome
    failed = [test for test, outcome in ended.items() if outcome == "failed"]
    skipped = [test for test, outcome in ended.items() if outcome == "skipped"]
    twice = [*first.twice, *second.twice]
    lines = []
    for title, tests in (
        ("Skipped, cannot run on this computer", skipped),
        ("Marked manual, to be run by hand", manual),
        ("DID NOT RUN", missing),
        ("RAN TWICE", twice),
        ("RAN BUT SHOULD NOT, or not in this run", wrong),
        ("FAILED", failed),
    ):
        if tests:
            lines += [f"{title}:", *(f"  {test}" for test in tests)]
    passed = len(ended) - len(failed) - len(skipped)
    lines.append(
        f"{len(found)} tests found: {passed} passed, {len(failed)} failed, "
        f"{len(skipped)} skipped, {len(manual)} manual, {len(missing)} did not run"
    )
    return lines, bool(found) and not (missing or twice or wrong or failed)


def run(arguments: list[str], quiet: bool = False) -> tuple[int, Recorder]:
    """Run pytest in a process of its own, so that no run changes the next one."""
    recorder = Recorder()
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "tests.json"
        command = [sys.executable, __file__, "--record", str(file), *arguments]
        done = subprocess.run(command, capture_output=quiet, text=True, errors="replace")
        if quiet and done.returncode:
            print(done.stdout, done.stderr)
        if file.exists():
            recorder.found, recorder.ended, recorder.twice = json.loads(file.read_text("utf-8"))
    return done.returncode, recorder


def main() -> int:
    code, everything = run(["--collect-only", "-q"], quiet=True)
    if code:
        print("The tests cannot be loaded.")
        return 1
    shared, alone, manual = split(everything.found)
    print(f"{len(everything.found)} tests found, {len(manual)} of them manual.")
    print(f"First {len(shared)} on several cores at once.", flush=True)
    first_code, first = run(SHARED)
    if alone:
        print(f"Now the other {len(alone)}, one at a time: they depend on time.")
        print("Then the coverage of all tests.", flush=True)
        second_code, second = run([*ALONE, *alone])
    else:  # without a name, pytest would run all tests, also the manual ones
        command = [sys.executable, "-m", "coverage", "report"]
        second_code, second = subprocess.run(command).returncode, Recorder()
    lines, good = summary(everything.found, first, second)
    print("\n=== All tests ===", *lines, sep="\n")
    return 0 if good and not first_code and not second_code else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--record"]:
        recorder = Recorder()
        code = pytest.main(sys.argv[3:], plugins=[recorder])
        Path(sys.argv[2]).write_text(
            json.dumps([recorder.found, recorder.ended, recorder.twice]), "utf-8"
        )
        sys.exit(code)
    sys.exit(main())
