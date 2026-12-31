"""What a finished interview shows about the exit criteria of the text interview (milestone M1).

Everything comes from the files of the interview, and from the log for the time that the results
took. Nothing is changed, and Claude is not used.
"""

import csv
import json
import logging
import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from interviewer.accuracy import average_chance, reported_chance
from interviewer.audit import ACCURACY_FILE, AUDIT_FILES, MASTERY_FILE
from interviewer.config import Settings
from interviewer.final_scores import FinalScores
from interviewer.interview_store import Interview, InterviewError, load_interview
from interviewer.logs import OLD_FILES_KEPT, log_event
from interviewer.metrics import T2_QUESTIONS
from interviewer.report import REPORT_FILE
from interviewer.score import reported_points
from interviewer.scoring_inputs import asked_claims
from interviewer.transcript_page import PAGE_FILE
from interviewer.verify import verify_scores

EXCHANGES = T2_QUESTIONS  # T-15
EXCHANGES_MINUTES = 30
MAX_RESULT_MINUTES = 3  # T-17


@dataclass(frozen=True)
class Criterion:
    name: str
    target: str
    measured: str
    result: Literal["Pass", "Fail", "Not measured"]


def measure_interview(settings: Settings, folder: Path) -> tuple[Interview, list[Criterion]]:
    """``InterviewError`` or ``TreeError``: it has no scores yet, or its files are damaged."""
    folder = folder.resolve()  # its name is in the log
    interview = load_interview(folder)
    if interview.end is None:
        raise InterviewError(f"The interview in {folder} is not over")
    verification = verify_scores(folder)
    saved = verification.saved
    different = len(verification.differences)
    missing = [
        name for name in (PAGE_FILE, REPORT_FILE, *AUDIT_FILES) if not (folder / name).exists()
    ]
    criteria = [
        Criterion(
            "Both scores",
            "Not provisional",
            f"Mastery {saved.mastery:.2f}, Accuracy {saved.accuracy:.2f}"
            + (", provisional" if saved.provisional else ""),
            _passed(not saved.provisional),
        ),
        Criterion(
            "Transcript, report and audit files",
            "All there",
            f"Missing: {', '.join(missing)}" if missing else "All there",
            _passed(not missing),
        ),
        Criterion(
            "Scores worked out again from the grades",
            "Identical",
            f"Differences: {different}" if different else "Identical",
            _passed(not different),
        ),
        _audit_numbers(folder, saved),
        _exchanges(interview),
        _time_to_results(settings, folder.name, interview.end.time),
    ]
    log_event(
        logging.INFO,
        "measure.interview",
        folder=folder,
        results={criterion.name: criterion.result for criterion in criteria},
    )
    return interview, criteria


def _passed(passed: bool) -> Literal["Pass", "Fail"]:
    return "Pass" if passed else "Fail"


def _audit_numbers(folder: Path, saved: FinalScores) -> Criterion:
    """Whether the numbers in the audit files give the scores, worked out here.

    No proof that the formulas for a spreadsheet do (T-5): those go by the place of a column, and
    the spreadsheet rounds in its own way.
    """
    name, target = "Audit files added up by the app", "The reported scores"
    try:
        topics = _rows(folder / MASTERY_FILE)
        reached = _rows(folder / ACCURACY_FILE)[1:]  # the first row has only the settings
        points = 100 * math.fsum(float(row["weight"]) * float(row["score"]) for row in topics)
        mastery = reported_points(points, all(float(row["score"]) == 1 for row in topics))
        chance = average_chance(
            (float(row["weight"]), float(row["calibrated_p"])) for row in reached
        )
        accuracy = reported_chance(chance, all(row["certain"] == "1" for row in reached))
    except FileNotFoundError:
        return Criterion(name, target, "A file is missing", "Fail")
    except OSError as error:
        raise InterviewError(f"cannot read the audit files: {error.strerror}") from error
    except (KeyError, TypeError, ValueError):  # such as after it was saved in a spreadsheet
        return Criterion(name, target, "A file is damaged or was changed", "Fail")
    same = (mastery, accuracy) == (saved.mastery, saved.accuracy)
    return Criterion(name, target, f"Mastery {mastery:.2f}, Accuracy {accuracy:.2f}", _passed(same))


def _rows(file: Path) -> list[dict[str, str]]:
    with file.open(encoding="utf-8-sig", newline="") as lines:
        return list(csv.DictReader(lines))


def _exchanges(interview: Interview) -> Criterion:
    """Only what the person answered counts, also to a follow up, not a silence."""
    said = [turn.speaker for turn in interview.turns]
    answers, silences = said.count("user"), said.count("app")
    claims = sum(bool(claim.answers) for claim in asked_claims(interview))
    name = f"Answers in {EXCHANGES_MINUTES} minutes (T-15)"
    target = f"{EXCHANGES.start} to {EXCHANGES.stop - 1}"
    measured = f"{answers} answers about {claims} claims, and {silences} silences"
    assert interview.end
    if interview.info.minutes != EXCHANGES_MINUTES:
        why = f"the interview was set to {interview.info.minutes} minutes"
    elif interview.end.reason != "time":
        why = f"the interview ended before its time was up ({interview.end.reason})"
    else:
        return Criterion(name, target, measured, _passed(answers in EXCHANGES))
    return Criterion(name, target, f"{measured}, but {why}", "Not measured")


def _time_to_results(settings: Settings, interview: str, ended: datetime) -> Criterion:
    """From the end of the interview until the app had made all results by itself."""
    name, target = "Results after the end (T-17)", f"At most {MAX_RESULT_MINUTES} minutes"
    why = "The log does not show that the app made them by itself"
    for event in _logged(settings.log_file, ("pipeline.done", "pipeline.failed")):
        # A later attempt, which the user asked for, says nothing about the time.
        if event.get("interview") != interview or event.get("automatic") is not True:
            continue
        minutes = (datetime.fromisoformat(event["time"]) - ended).total_seconds() / 60
        if minutes < 0:
            why = "The log has a time from before the end of the interview"
        elif event["event"] == "pipeline.done" and event["state"] in ("done", "leaks unchecked"):
            result = _passed(minutes <= MAX_RESULT_MINUTES)
            return Criterion(name, target, f"{minutes:.1f} minutes", result)
        else:
            why = f"The app did not get them done by itself ({event['state']})"
    return Criterion(name, target, why, "Not measured")


def _logged(log_file: Path, names: Sequence[str]) -> Iterator[dict[str, Any]]:
    """The events with one of these names, the oldest first."""
    older = [
        log_file.with_name(f"{log_file.name}.{number}") for number in range(OLD_FILES_KEPT, 0, -1)
    ]
    for file in (*older, log_file):
        try:
            text = file.read_text("utf-8", errors="replace")
        except FileNotFoundError:
            continue
        except OSError as error:
            raise InterviewError(f"cannot read {file}: {error.strerror}") from error
        for line in text.splitlines():
            if any(name in line for name in names):
                try:
                    event = json.loads(line)
                except ValueError:  # the app ended while it wrote it
                    continue
                if event.get("event") in names:
                    yield event
