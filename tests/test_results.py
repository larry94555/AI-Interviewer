"""The results of the interviews, as the app's page gets them."""

from pathlib import Path

import pytest
from fake_model import fake_app
from fastapi.testclient import TestClient
from test_interview_store import (  # noqa: F401
    events,
    interview,
    models,
    settings,
    workspace,
)

from interviewer.config import Settings
from interviewer.gate import SCORES_FILE
from interviewer.interview_store import INFO_FILE, Interview
from interviewer.report import NO_SCORES, REPORT_FILE
from interviewer.results import interview_names
from interviewer.scoring_inputs import GRADING_FILE
from interviewer.server import HOST
from interviewer.transcript_page import PAGE_FILE


@pytest.fixture
def app(settings: Settings) -> TestClient:  # noqa: F811
    return TestClient(fake_app(), base_url=f"http://{HOST}")


def write_results(folder: Path, report: str) -> None:
    """As much of the results as the page looks at."""
    (folder / GRADING_FILE).write_text('{"ended": "1"}', "utf-8")
    (folder / SCORES_FILE).write_text('{"graded": "1", "leaks": []}', "utf-8")
    (folder / REPORT_FILE).write_text(report, "utf-8")


def test_a_report_is_there_once_it_is_written(app: TestClient, interview: Interview) -> None:  # noqa: F811
    folder = interview.folder
    assert app.get("/api/interviews").json() == [folder.name]
    address = f"/api/interviews/{folder.name}"
    assert app.get(f"{address}/report").json() == {
        "folder": str(folder),
        "state": "not over",
        "error": None,
        "report": None,
    }
    write_results(folder, "# Résults")
    assert app.get(f"{address}/report").json()["report"] == "# Résults"


@pytest.mark.parametrize(
    ("file", "text"),
    [
        (GRADING_FILE, None),
        (GRADING_FILE, '{"ended": null}'),
        (GRADING_FILE, '{"ended": "2"}'),  # graded again
        (SCORES_FILE, None),
        (SCORES_FILE, "{"),
    ],
)
def test_a_report_of_other_grades_or_scores_is_not_given(
    app: TestClient,
    interview: Interview,  # noqa: F811
    file: str,
    text: str | None,
) -> None:
    write_results(interview.folder, "# Old scores")
    address = f"/api/interviews/{interview.folder.name}/report"
    assert app.get(address).json()["report"] == "# Old scores"
    (interview.folder / file).unlink()
    if text:
        (interview.folder / file).write_text(text, "utf-8")
    assert app.get(address).json()["report"] is None


def test_a_report_that_says_why_there_are_no_scores_is_given(
    app: TestClient,
    interview: Interview,  # noqa: F811
) -> None:
    write_results(interview.folder, NO_SCORES)
    (interview.folder / SCORES_FILE).unlink()
    answer = app.get(f"/api/interviews/{interview.folder.name}/report")
    assert answer.json()["report"] == NO_SCORES


def test_the_transcript_can_do_nothing_but_be_read(app: TestClient, interview: Interview) -> None:  # noqa: F811
    address = f"/api/interviews/{interview.folder.name}/transcript"
    answer = app.get(address)
    assert (answer.status_code, "interviewer gate" in answer.json()["error"]) == (404, True)
    (interview.folder / PAGE_FILE).write_text("<h1>Transcript</h1>", "utf-8")
    answer = app.get(address)
    assert answer.text == "<h1>Transcript</h1>"
    assert answer.headers["content-type"].startswith("text/html")
    assert answer.headers["content-security-policy"].startswith("default-src 'none';")


@pytest.mark.parametrize("name", ["other", "..", "%2e%2e", "..%5Csecret", "%2e%2e%2Fsecret"])
def test_only_an_interview_can_be_read(
    app: TestClient,
    interview: Interview,  # noqa: F811
    settings: Settings,  # noqa: F811
    name: str,
) -> None:
    secret = settings.data_dir / "secret"
    secret.mkdir()
    for file in (INFO_FILE, REPORT_FILE):
        (secret / file).write_text("secret", "utf-8")
    answer = app.get(f"/api/interviews/{name}/report")
    assert answer.status_code == 404
    assert "report" not in answer.json()


def test_the_newest_interview_is_first_and_other_folders_are_none(tmp_path: Path) -> None:
    assert interview_names(tmp_path / "none") == []
    for name in ("2026-01-02-100000-b", "2026-01-10-090000-a", "2026-01-02-090000-c"):
        (tmp_path / name).mkdir()
        (tmp_path / name / INFO_FILE).write_text("{}", "utf-8")
    (tmp_path / "2027-01-01-000000-empty").mkdir()
    assert [name[:13] for name in interview_names(tmp_path)] == [
        "2026-01-10-09",
        "2026-01-02-10",
        "2026-01-02-09",
    ]


def test_a_report_that_cannot_be_read_is_explained(
    app: TestClient,
    interview: Interview,  # noqa: F811
    settings: Settings,  # noqa: F811
) -> None:
    write_results(interview.folder, "")
    (interview.folder / REPORT_FILE).write_bytes(b"\xff\xfe")
    answer = app.get(f"/api/interviews/{interview.folder.name}/report")
    assert answer.status_code == 404
    assert f"cannot read {interview.folder / REPORT_FILE}" in answer.json()["error"]
    (event,) = events(settings, "results.read_failed")
    assert event["error"] == "UnicodeDecodeError"
