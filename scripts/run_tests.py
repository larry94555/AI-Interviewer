"""Runs every test, and fails if one of them did not run. Part of check.bat.

First come the tests that can share the computer, on several cores at once. Then, one at a time,
those marked "alone". What is found is counted apart from both runs and compared with what ran.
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

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        for item in session.items:
            self.found[item.nodeid] = [marker.name for marker in item.iter_markers()]

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.failed or self.ended.get(report.nodeid, "passed") == "passed":
            self.ended[report.nodeid] = report.outcome


def summary(found: dict[str, list[str]], runs: list[dict[str, str]]) -> tuple[list[str], bool]:
    """What to print, and whether every test ran and none failed."""
    ended = {test: outcome for run in runs for test, outcome in run.items()}
    manual = [test for test, markers in found.items() if "manual" in markers]
    missing = [test for test in found if test not in ended and test not in manual]
    failed = [test for test, outcome in ended.items() if outcome == "failed"]
    skipped = [test for test, outcome in ended.items() if outcome == "skipped"]
    lines = []
    for title, tests in (
        ("Skipped, cannot run on this computer", skipped),
        ("Marked manual, to be run by hand", manual),
        ("DID NOT RUN", missing),
        ("FAILED", failed),
    ):
        if tests:
            lines += [f"{title}:", *(f"  {test}" for test in tests)]
    passed = len(ended) - len(failed) - len(skipped)
    lines.append(
        f"{len(found)} tests found: {passed} passed, {len(failed)} failed, "
        f"{len(skipped)} skipped, {len(manual)} manual, {len(missing)} did not run"
    )
    return lines, bool(found) and not missing and not failed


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
            recorder.found, recorder.ended = json.loads(file.read_text("utf-8"))
    return done.returncode, recorder


def main() -> int:
    code, everything = run(["--collect-only", "-q"], quiet=True)
    if code:
        print("The tests cannot be loaded.")
        return 1
    alone = [
        test
        for test, markers in everything.found.items()
        if "alone" in markers and "manual" not in markers
    ]
    count = len(everything.found)
    print(f"{count} tests found. First {count - len(alone)} on several cores at once.", flush=True)
    first_code, first = run(SHARED)
    print(f"Now the other {len(alone)}, one at a time: they depend on time.")
    print("Then the coverage of all tests.", flush=True)
    second_code, second = run([*ALONE, *alone])
    lines, good = summary(everything.found, [first.ended, second.ended])
    print("\n=== All tests ===", *lines, sep="\n")
    return 0 if good and not first_code and not second_code else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--record"]:
        recorder = Recorder()
        code = pytest.main(sys.argv[3:], plugins=[recorder])
        Path(sys.argv[2]).write_text(json.dumps([recorder.found, recorder.ended]), "utf-8")
        sys.exit(code)
    sys.exit(main())
