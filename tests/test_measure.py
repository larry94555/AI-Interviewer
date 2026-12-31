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
    """Holds an interview with so many answers and a silence, and gives its folder, scored."""

    def score(answers: int = 3, reason: EndReason = "time") -> Path:
        ask(interview, "A-c1", *["It caches it."] * answers)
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
    entry: dict[str, Any] = {"time": time, "event": "pipeline.done", "interview": folder.name}
    entry |= {"state": "done", "automatic": True}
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
        "Audit": (shown, "Pass"),
        "Answers": ("25 answers about 1 claims, and 1 silences", "Pass"),
        "Results": ("2.0 minutes", "Pass"),
    }
    assert found == measure(folder)
    assert {file.name: file.read_bytes() for file in folder.iterdir()} == before
    assert set(events(settings, "measure.interview")[0]["results"].values()) == {"Pass"}


@pytest.mark.parametrize(("answers", "result"), [(24, "Fail"), (40, "Pass"), (41, "Fail")])
def test_the_answers_have_a_range(
    score: Score, measure: Measure, answers: int, result: str
) -> None:
    assert measure(score(answers))["Answers"][1] == result


def test_a_silence_is_no_answer(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    measure: Measure,
) -> None:
    claims = [claim.id for _, topic in interview.tree.walk() for claim in topic.claims]
    for claim_id in claims[:30]:
        ask(interview, claim_id)
        silence(interview)
    ask(interview, claims[30], "It caches it.")
    ask(interview, claims[31])  # left open
    interview.finish("time")
    assert grade(Grader(*[graded("Met", (92, "caches it"))] * 3)) == 0
    run_gate(interview.folder)
    expected = ("1 answers about 1 claims, and 30 silences", "Fail")
    assert measure()["Answers"] == expected


def test_an_interview_of_another_length_says_nothing_about_30_minutes(
    score: Score, measure: Measure
) -> None:
    folder = score(25, "user")
    measured, result = measure(folder)["Answers"]
    assert "ended before its time was up (user)" in measured
    assert result == "Not measured"
    change(folder / INFO_FILE, minutes=10)
    measured, result = measure(folder)["Answers"]
    assert "set to 10 minutes" in measured
    assert result == "Not measured"


def test_the_time_of_the_results_is_from_the_log(
    score: Score,
    measure: Measure,
    settings: Settings,  # noqa: F811
) -> None:
    folder = score()
    log_results(settings, folder, 1, interview="another one")
    with settings.log_file.open("a", encoding="utf-8") as file:
        file.write('{"event": "pipeline.done", "inter\n')  # a crash
    assert measure(folder)["Results"] == (
        "The log does not show that the app made them by itself",
        "Not measured",
    )
    log_results(settings, folder, 3.5)
    log_results(settings, folder, 9, automatic=False)  # made again later
    # The log goes on in a new file when it is full.
    shutil.copy(settings.log_file, settings.log_file.with_name("interviewer.log.1"))
    settings.log_file.write_text("", "utf-8")
    assert measure(folder)["Results"] == ("3.5 minutes", "Fail")


@pytest.mark.parametrize("event", ["pipeline.failed", "pipeline.done"])
def test_a_retry_by_the_user_has_no_time(
    score: Score,
    measure: Measure,
    settings: Settings,  # noqa: F811
    event: str,
) -> None:
    folder = score()
    log_results(settings, folder, 2, automatic=False)
    unknown = "The log does not show that the app made them by itself"
    assert measure(folder)["Results"] == (unknown, "Not measured")
    log_results(settings, folder, 1, event=event, state="provisional")
    failed = "The app did not get them done by itself (provisional)"
    assert measure(folder)["Results"] == (failed, "Not measured")


def test_a_time_from_before_the_end_is_refused(
    score: Score,
    measure: Measure,
    settings: Settings,  # noqa: F811
) -> None:
    folder = score()
    log_results(settings, folder, -1)
    assert measure(folder)["Results"] == (
        "The log has a time from before the end of the interview",
        "Not measured",
    )


def test_what_is_wrong_fails(score: Score, measure: Measure) -> None:
    folder = score()
    scores = json.loads((folder / SCORES_FILE).read_text("utf-8"))
    change(folder / SCORES_FILE, mastery=scores["mastery"] + 1, provisional=True)
    (folder / CHECKS_FILE).unlink()
    found = measure(folder)
    assert found["Both"][0].endswith(", provisional")
    assert found["Transcript,"][0] == f"Missing: {CHECKS_FILE}"
    assert {found[name][1] for name in ("Both", "Transcript,", "Scores", "Audit")} == {"Fail"}


def test_changed_audit_files_fail(score: Score, measure: Measure) -> None:
    folder = score()
    with (folder / MASTERY_FILE).open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    rows[0]["score"] = "1"
    with (folder / MASTERY_FILE).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, rows[0])
        writer.writeheader()
        writer.writerows(rows)
    assert measure(folder)["Audit"][1] == "Fail"
    (folder / MASTERY_FILE).write_text("topic_id;weight\nA;1\n", "utf-8")
    assert measure(folder)["Audit"] == ("A file is damaged or was changed", "Fail")
    (folder / ACCURACY_FILE).unlink()
    (folder / MASTERY_FILE).unlink()
    assert measure(folder)["Audit"] == ("A file is missing", "Fail")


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
