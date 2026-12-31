"""The results of the interviews, for the app's page, and how far each one is."""

import json
import logging
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from interviewer.gate import SCORES_FILE
from interviewer.grader import REGRADED_ALREADY
from interviewer.interview_store import END_FILE, INFO_FILE
from interviewer.locks import when_free
from interviewer.logs import log_event
from interviewer.report import NO_SCORES, REPORT_FILE
from interviewer.scoring_inputs import GRADING_FILE
from interviewer.transcript_page import PAGE_FILE

# What the app does for an interview at the moment, see ``pipeline``.
Step = Literal["waiting", "grading", "scoring", "regrading"]
# How far the files of an interview are, if the app does nothing for it. ``web/results.ts`` says
# what each one means: change both together.
SavedState = Literal[
    "not over",
    "incomplete",  # not graded, as something said is missing: the user must want it
    "not graded",
    "grading failed",  # or stopped
    "scoring failed",  # or not done since the last grading
    "no scores",
    "provisional",
    "rejected",  # provisional, and the rejected grades are not made again
    "leaks unchecked",
    "done",
]
_WITH_REPORT = ("no scores", "provisional", "rejected", "leaks unchecked", "done")


class NoResult(Exception):
    """There is no such interview or file, or it cannot be read. Written for the user."""


class ReportView(BaseModel):
    model_config = ConfigDict(frozen=True)

    folder: str
    state: Step | SavedState
    error: str | None  # why the last try failed, if the app knows
    report: str | None  # Markdown. None: there is none of the grades as they are now


def interview_names(interviews_dir: Path) -> list[str]:
    """The newest first: their names begin with the time.

    One that a link leads to is not listed: it can be anywhere on the computer.
    """
    files = interviews_dir.resolve().glob(f"*/{INFO_FILE}")
    return sorted((file.parent.name for file in files if file.resolve() == file), reverse=True)


def read_report(
    interviews_dir: Path,
    name: str,
    step: Step | None = None,
    error: str | None = None,
    refusal: str | None = None,
) -> ReportView:
    """``step`` and ``error``: what the app does for this interview now, and why it failed.
    ``refusal``: why it did not have rejected grades made again.

    A report is only given if it is of the grades and scores that are there now.
    """
    folder = interview_folder(interviews_dir, name)
    # Before the report, so that nobody is told that all is done without getting the report.
    results = _results_state(folder)
    state = step or saved_state(folder)
    if state == "done":
        error = None  # it was mended somewhere else
    elif state == "not graded" and error:
        state = "grading failed"
    elif state == "provisional" and refusal:
        state = "rejected"
    if state == "rejected":
        error = refusal or REGRADED_ALREADY
    report = _read(folder / REPORT_FILE) if results in _WITH_REPORT else None
    return ReportView(folder=str(folder), state=state, error=error, report=report)


def saved_state(folder: Path) -> SavedState:
    end = _fields(folder / END_FILE)
    if end is None:
        return "not over"
    state = _results_state(folder)
    return "incomplete" if state == "not graded" and end.get("incomplete") else state


def _results_state(folder: Path) -> SavedState:
    """That of the grades, the scores and the report, however the interview ended."""
    grading = _fields(folder / GRADING_FILE)
    if grading is None:
        return "not graded"
    ended = grading.get("ended")
    if ended is None and not grading.get("regraded"):
        return "grading failed"
    scores = _fields(folder / SCORES_FILE)
    if scores is None:
        # Else the report has scores of before, or there is none.
        why = NO_SCORES in (_read(folder / REPORT_FILE) or "")
        return "no scores" if why else "scoring failed"
    if scores.get("graded") != ended or not (folder / REPORT_FILE).exists():
        return "scoring failed"
    if scores.get("provisional"):
        # The end can be confirmed later on. All else is about the grades, and those are made again
        # once only.
        mended = ended is not None and grading.get("regraded")
        checks = {problem["check"] for problem in scores.get("problems", ())}
        return "rejected" if mended and checks != {"end"} else "provisional"
    return "done" if scores.get("leaks") is not None else "leaks unchecked"


def _fields(file: Path) -> dict[str, Any] | None:
    """None if there is no such file, and nothing in it if it is damaged: a new try says why."""
    try:
        data = json.loads(when_free(file.read_bytes))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_transcript(interviews_dir: Path, name: str) -> str:
    page = _read(interview_folder(interviews_dir, name) / PAGE_FILE)
    if page is None:
        raise NoResult(f"The interview {name} has no {PAGE_FILE} yet: run `interviewer gate`")
    return page


def interview_folder(interviews_dir: Path, name: str) -> Path:
    if name not in interview_names(interviews_dir):  # so never a path to somewhere else
        raise NoResult(f"There is no interview {name}")
    return interviews_dir / name


def _read(file: Path) -> str | None:
    try:
        return when_free(lambda: file.read_text("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        log_event(logging.ERROR, "results.read_failed", file=file, error=type(error).__name__)
        raise NoResult(f"cannot read {file}: {error}") from error
