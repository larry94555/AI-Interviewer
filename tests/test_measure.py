"""`interviewer measure interview`: what a finished interview shows about the exit of M1."""

import csv
import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_grader import Grade as RunGrader
from test_grader import Grader, ask, grade, graded, silence  # noqa: F401
from test_interview_store import (  # noqa: F401
    events,
    interview,
    models,
    settings,
    workspace,
)

from interviewer.audit import ACCURACY_FILE, CHECKS_FILE, MASTERY_FILE
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.gate import SCORES_FILE, run_gate
from interviewer.interview_store import END_FILE, INFO_FILE, EndReason, Interview

Score = Callable[..., Path]


@pytest.fixture
def score(interview: Interview, grade: RunGrader) -> Score:  # noqa: F811
    """Holds an interview with this many exchanges, and gives its folder, with the scores."""

    def score(exchanges: int = 3, reason: EndReason = "time") -> Path:
        ask(interview, "A-c1", *["It caches it."] * (exchanges - 1))
        ask(interview, "A-c2")
        silence(interview)
        interview.finish(reason)
        assert grade(Grader(*[graded("Partially met", (2, "caches it"))] * 3)) == 0
        run_gate(interview.folder)
        return interview.folder

    return score


def log_results(settings: Settings, folder: Path, minutes: float, **fields: Any) -> None:  # noqa: F811
    """What the app logs once the results are made, this long after the end of the interview."""
    end = datetime.fromisoformat(json.loads((folder / END_FILE).read_text("utf-8"))["time"])
    time = (end + timedelta(minutes=minutes)).astimezone(UTC).isoformat()
    entry = {"time": time, "event": "pipeline.done", "interview": folder.name, "state": "done"}
    with settings.log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry | fields) + "\n")


def change(file: Path, **values: Any) -> None:
    file.write_text(json.dumps(json.loads(file.read_text("utf-8")) | values), "utf-8")


@pytest.fixture
def measure(capsys: pytest.CaptureFixture[str]) -> Callable[..., dict[str, tuple[str, str]]]:
    def measure(*folder: Path) -> dict[str, tuple[str, str]]:
        """What was measured and the result, by the first word of the criterion."""
        capsys.readouterr()
        assert main(["measure", "interview", *map(str, folder)]) == 0
        lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("| ")]
        cells = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[1:]]
        return {name.split()[0]: (measured, result) for name, _, measured, result in cells}

    return measure


Measure = Callable[..., dict[str, tuple[str, str]]]


def test_a_good_interview_passes_and_the_newest_is_the_default(
    score: Score,
    measure: Measure,
    settings: Settings,  # noqa: F811
) -> None:
    folder = score(25)
    log_results(settings, folder, 2)
    before = {file.name: file.read_bytes() for file in folder.iterdir()}
    found = measure()
    scores = json.loads(before[SCORES_FILE])
    shown = f"Mastery {scores['mastery']:.2f}, Accuracy {scores['accuracy']:.2f}"
    assert 0 < scores["mastery"] < 100 and 0 < scores["accuracy"] < 100
    assert found == {
        "Both": (shown, "Pass"),
        "Transcript,": ("All there", "Pass"),
        "Scores": ("Identical", "Pass"),
        "Formulas": (shown, "Pass"),
        "Exchanges": ("25, about 2 claims", "Pass"),
        "Results": ("2.0 minutes", "Pass"),
    }
    assert found == measure(folder)
    assert {file.name: file.read_bytes() for file in folder.iterdir()} == before
    assert set(events(settings, "measure.interview")[0]["results"].values()) == {"Pass"}


@pytest.mark.parametrize(("exchanges", "result"), [(24, "Fail"), (40, "Pass"), (41, "Fail")])
def test_the_exchanges_have_a_range(
    score: Score, measure: Measure, exchanges: int, result: str
) -> None:
    assert measure(score(exchanges))["Exchanges"][1] == result


def test_an_interview_of_another_length_says_nothing_about_30_minutes(
    score: Score, measure: Measure
) -> None:
    folder = score(25, "user")
    measured, result = measure(folder)["Exchanges"]
    assert "ended before its time was up (user)" in measured
    assert result == "Not measured"
    change(folder / INFO_FILE, minutes=10)
    measured, result = measure(folder)["Exchanges"]
    assert "set to 10 minutes" in measured
    assert result == "Not measured"


def test_the_time_of_the_results_is_from_the_log(
    score: Score,
    measure: Measure,
    settings: Settings,  # noqa: F811
) -> None:
    folder = score()
    log_results(settings, folder, 1, interview="another one")
    log_results(settings, folder, 1, state="no scores")
    with settings.log_file.open("a", encoding="utf-8") as file:
        file.write('{"event": "pipeline.done", "inter\n')  # a crash
    assert measure(folder)["Results"] == ("The log has no time for it", "Not measured")
    log_results(settings, folder, 3.5)
    log_results(settings, folder, 9)  # made again later
    # The log goes on in a new file when it is full.
    shutil.copy(settings.log_file, settings.log_file.with_name("interviewer.log.1"))
    settings.log_file.write_text("", "utf-8")
    assert measure(folder)["Results"] == ("3.5 minutes", "Fail")


def test_what_is_wrong_fails(score: Score, measure: Measure) -> None:
    folder = score()
    scores = json.loads((folder / SCORES_FILE).read_text("utf-8"))
    change(folder / SCORES_FILE, mastery=scores["mastery"] + 1, provisional=True)
    (folder / CHECKS_FILE).unlink()
    found = measure(folder)
    assert found["Both"][0].endswith(", provisional")
    assert found["Transcript,"][0] == f"Missing: {CHECKS_FILE}"
    assert {found[name][1] for name in ("Both", "Transcript,", "Scores", "Formulas")} == {"Fail"}


def test_changed_audit_files_fail(score: Score, measure: Measure) -> None:
    folder = score()
    with (folder / MASTERY_FILE).open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    rows[0]["score"] = "1"
    with (folder / MASTERY_FILE).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, rows[0])
        writer.writeheader()
        writer.writerows(rows)
    assert measure(folder)["Formulas"][1] == "Fail"
    (folder / MASTERY_FILE).write_text("topic_id;weight\nA;1\n", "utf-8")
    assert measure(folder)["Formulas"] == ("A file is damaged or was changed", "Fail")
    (folder / ACCURACY_FILE).unlink()
    (folder / MASTERY_FILE).unlink()
    assert measure(folder)["Formulas"] == ("A file is missing", "Fail")


def test_there_must_be_a_finished_interview_with_scores(
    settings: Settings,  # noqa: F811
    request: pytest.FixtureRequest,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["measure", "interview"]) == 1
    assert "There is no interview in" in capsys.readouterr().err
    held: Interview = request.getfixturevalue("interview")
    assert main(["measure", "interview"]) == 1
    assert "is not over" in capsys.readouterr().err
    held.finish("user")
    assert main(["measure", "interview"]) == 1
    assert "interviewer" in capsys.readouterr().err
