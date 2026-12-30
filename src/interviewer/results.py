"""The results of the interviews, for the app's page. ``interviewer gate`` writes them."""

import logging
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from interviewer.interview_store import INFO_FILE
from interviewer.logs import log_event
from interviewer.report import REPORT_FILE
from interviewer.transcript_page import PAGE_FILE


class NoResult(Exception):
    """There is no such interview or file, or it cannot be read. Written for the user."""


class ReportView(BaseModel):
    model_config = ConfigDict(frozen=True)

    folder: str
    report: str | None  # Markdown. None: not written yet, so the results are not complete


def interview_names(interviews_dir: Path) -> list[str]:
    """The newest first: their names begin with the time.

    One that a link leads to is not listed: it can be anywhere on the computer.
    """
    files = interviews_dir.resolve().glob(f"*/{INFO_FILE}")
    return sorted((file.parent.name for file in files if file.resolve() == file), reverse=True)


def read_report(interviews_dir: Path, name: str) -> ReportView:
    folder = _folder(interviews_dir, name)
    return ReportView(folder=str(folder), report=_read(folder / REPORT_FILE))


def read_transcript(interviews_dir: Path, name: str) -> str:
    page = _read(_folder(interviews_dir, name) / PAGE_FILE)
    if page is None:
        raise NoResult(f"The interview {name} has no {PAGE_FILE} yet: run `interviewer gate`")
    return page


def _folder(interviews_dir: Path, name: str) -> Path:
    if name not in interview_names(interviews_dir):  # so never a path to somewhere else
        raise NoResult(f"There is no interview {name}")
    return interviews_dir / name


def _read(file: Path) -> str | None:
    try:
        return file.read_text("utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        log_event(logging.ERROR, "results.read_failed", file=file, error=type(error).__name__)
        raise NoResult(f"cannot read {file}: {error}") from error
