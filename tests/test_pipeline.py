"""What follows an interview by itself, in the app's server, with a stand-in for Claude."""

import asyncio
import json
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, fake_app
from fastapi.testclient import TestClient
from test_gate import talk  # noqa: F401
from test_grader import Grader, ask, graded
from test_interview_store import (  # noqa: F401
    events,
    interview,
    models,
    settings,
    workspace,
)

from interviewer import grader, pipeline
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.gate import SCORES_FILE
from interviewer.interview_store import END_FILE, Interview
from interviewer.model import ModelError
from interviewer.model_config import ModelConfig
from interviewer.report import REPORT_FILE
from interviewer.scoring_inputs import GRADING_FILE, INPUTS_FILE, AskedClaim, Evidence, asked_claims
from interviewer.server import HOST

URL = f"http://{HOST}:8760"
WORKING = ("waiting", "grading", "scoring", "regrading")
BAD = Evidence(turn=2, start=0, end=2, quote="no")
View = dict[str, Any]


class App:
    """The running app, with the answers of this client."""

    def __init__(self, client: FakeModelClient) -> None:
        self.http = TestClient(fake_app(client), base_url=URL, headers={"origin": URL})

    def view(self, folder: Path) -> View:
        answer = self.http.get(f"/api/interviews/{folder.name}/report")
        assert answer.status_code == 200, answer.text
        view: View = answer.json()
        return view

    def start(self, folder: Path) -> None:
        answer = self.http.post(f"/api/interviews/{folder.name}/grading")
        assert answer.status_code == 202

    def until(self, folder: Path, done: Callable[[View], bool]) -> View:
        give_up = time.monotonic() + 20
        while not done(view := self.view(folder)):
            assert time.monotonic() < give_up, view
            time.sleep(0.01)
        return view

    def grade(self, folder: Path) -> View:
        """Press the button, and wait for what comes of it."""
        self.start(folder)
        return self.until(folder, lambda view: view["state"] not in WORKING)


@pytest.fixture
def client() -> Grader:
    return Grader()


@pytest.fixture
def app(client: Grader, settings: Settings) -> Iterator[App]:  # noqa: F811
    app = App(client)
    with app.http:
        yield app


@pytest.fixture
def folder(talk: Interview) -> Path:  # noqa: F811
    talk.finish("user")
    return talk.folder


def steps(settings: Settings) -> list[str]:  # noqa: F811
    return [event["step"] for event in events(settings, "pipeline.step")]


def reject_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate rejects the first grade that is given."""
    real = grader.find_quotes
    calls = iter([BAD])
    monkeypatch.setattr(
        grader, "find_quotes", lambda *args: (bad,) if (bad := next(calls, None)) else real(*args)
    )


def test_all_results_are_made(app: App, folder: Path, settings: Settings) -> None:  # noqa: F811
    assert app.view(folder)["state"] == "not graded"
    view = app.grade(folder)
    assert (view["state"], view["error"]) == ("done", None)
    assert view["report"].startswith("# Results")
    names = {file.name for file in folder.iterdir()}
    assert {SCORES_FILE, "audit_mastery.csv", "transcript.html"} <= names
    assert steps(settings) == ["grading", "scoring"]
    (done,) = events(settings, "pipeline.done")
    assert (done["interview"], done["state"]) == (folder.name, "done")
    assert done["automatic"] is False  # it was the button


@pytest.mark.parametrize("action", ["replace", "unlink", "read_text", "read_bytes"])
def test_a_file_that_is_in_use_for_a_moment_stops_nothing(
    app: App,
    folder: Path,
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    # As on Windows, when the page reads a result while the app writes it.
    real = getattr(Path, action)
    results = {REPORT_FILE, SCORES_FILE, GRADING_FILE}
    refused: set[str] = set()

    def busy(self: Path, *args: Any, **kwargs: Any) -> Any:
        used = {self.name, *(Path(arg).name for arg in args if isinstance(arg, Path))}
        if new := (used & results) - refused:
            refused.update(new)
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kwargs)

    assert app.grade(folder)["state"] == "done"  # so that all files are there
    with (folder / GRADING_FILE).open("r+", encoding="utf-8") as file:
        changed = json.load(file) | {"leaks": None}  # so that all three are written again
        file.seek(0)
        file.truncate()
        json.dump(changed, file)
    monkeypatch.setattr(Path, action, busy)
    # The grader also uses read_bytes, but the page reads none of its files during a grading.
    view = app.view(folder) if action == "read_bytes" else app.grade(folder)
    assert refused
    assert (view["state"], view["error"]) == ("done", None)
    assert events(settings, "results.read_failed") == []
    assert events(settings, "pipeline.failed") == []


def test_a_rejected_grade_is_made_again(
    app: App,
    folder: Path,
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reject_once(monkeypatch)
    assert app.grade(folder)["state"] == "done"
    assert steps(settings) == ["grading", "scoring", "regrading", "scoring"]


# 6 grades, the stated scores and the leak check: then come those of the regrade.
@pytest.mark.parametrize("client", [Grader(*[None] * 8, ModelError("no <b>answer</b>"))])
def test_a_regrade_that_fails_leaves_provisional_scores_and_can_be_resumed(
    app: App,
    client: Grader,
    folder: Path,
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reject_once(monkeypatch)
    view = app.grade(folder)
    assert (view["state"], view["error"]) == ("provisional", "no <b>answer</b>")
    assert "PROVISIONAL" in view["report"]
    (failed,) = events(settings, "pipeline.failed")
    assert (failed["step"], failed["state"]) == ("regrading", "provisional")
    assert failed["error"] == "ModelError"

    asked = len(client.asked)
    view = app.grade(folder)
    assert (view["state"], view["error"]) == ("done", None)
    assert len(client.asked) == asked + 2  # only the grade that is missing, and the stated scores


@pytest.mark.parametrize("client", [Grader(graded("Met", (4, "caches it")), ModelError("no"))])
def test_a_grading_that_fails_goes_on_where_it_was(
    app: App, client: Grader, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(grader, "RUNS", 1)
    view = app.grade(folder)
    assert (view["state"], view["error"], view["report"]) == ("grading failed", "no", None)
    assert app.grade(folder)["state"] == "done"
    assert len(client.asked) == 5  # the one that failed is asked for twice


@pytest.mark.parametrize("client", [Grader(None, None, None, ModelError("no"))])
def test_a_leak_check_that_fails_can_be_made_later(
    app: App, client: Grader, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(grader, "RUNS", 1)
    assert app.grade(folder)["state"] == "leaks unchecked"
    assert app.grade(folder)["state"] == "done"
    assert len(client.asked) == 5


def test_an_error_that_nobody_expected_is_shown(
    app: App, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_: Path) -> None:
        raise ZeroDivisionError("private")

    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "run_gate", broken)
        view = app.grade(folder)
    assert view["state"] == "scoring failed"
    assert view["error"] == "Something went wrong in the app (ZeroDivisionError)"
    assert app.grade(folder)["state"] == "done"


def test_a_grading_that_cannot_begin_has_failed(
    app: App, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (folder / "topics.json").rename(folder / "away")
    view = app.grade(folder)
    assert view["state"] == "grading failed" and "topics.json" in view["error"]


def test_one_interview_is_graded_after_the_other(
    app: App,
    folder: Path,
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    second = folder.with_name("second")
    shutil.copytree(folder, second)
    may = threading.Event()

    def hold(interview: Interview) -> list[AskedClaim]:  # noqa: F811
        assert may.wait(20)
        return asked_claims(interview)

    monkeypatch.setattr(grader, "asked_claims", hold)
    app.start(folder)
    app.until(folder, lambda view: view["state"] == "grading")
    app.start(folder)  # a second time: nothing happens
    app.start(second)
    assert app.view(second)["state"] == "waiting"  # and the server goes on
    may.set()
    assert app.until(second, lambda view: view["state"] not in WORKING)["state"] == "done"
    names = [event["interview"] for event in events(settings, "pipeline.done")]
    assert names == [folder.name, second.name]


def test_the_app_can_stop_during_a_grading(folder: Path, settings: Settings) -> None:  # noqa: F811
    slow = Grader()
    slow.delay = 60
    app = App(slow)
    start = time.monotonic()
    with app.http:
        app.start(folder)
        app.until(folder, lambda _: bool(slow.asked))
    assert time.monotonic() - start < 20
    (failed,) = events(settings, "pipeline.failed")
    assert (failed["error"], failed["state"]) == ("stopped", "grading failed")

    app = App(Grader())  # the app is started again
    with app.http:
        view = app.view(folder)
        assert (view["state"], view["error"]) == ("grading failed", None)
        assert app.grade(folder)["state"] == "done"


def test_a_retry_after_a_failure_is_told_apart_from_the_first_try(
    folder: Path,
    settings: Settings,  # noqa: F811
    models: ModelConfig,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def by_itself() -> None:  # as the controller starts it
        line = pipeline.Pipeline(settings, models, lambda: Grader(ModelError("gone")))
        line.start(folder)
        while line.step(folder.name):
            await asyncio.sleep(0.01)

    asyncio.run(by_itself())
    with (retry := App(Grader())).http:
        assert retry.grade(folder)["state"] == "done"
    (failed,) = events(settings, "pipeline.failed")
    (done,) = events(settings, "pipeline.done")
    assert (failed["automatic"], done["automatic"]) == (True, False)
    assert main(["measure", "interview", str(folder)]) == 0
    row = capsys.readouterr().out.splitlines()[-1]
    assert "(T-17)" in row and "did not get them done by itself" in row
    assert row.endswith("| Not measured |")


def test_nothing_starts_once_the_app_stops(
    folder: Path,
    settings: Settings,  # noqa: F811
    models: ModelConfig,  # noqa: F811
) -> None:
    client = Grader()

    async def stop_first(waits: bool) -> None:
        line = pipeline.Pipeline(settings, models, lambda: client)
        if waits:
            line.start(folder)
        await line.stop()
        line.start(folder)
        assert line.step(folder.name) is None

    for waits in (False, True):
        asyncio.run(stop_first(waits))
    assert client.asked == []


def test_an_interview_that_is_not_over_is_not_graded(app: App, talk: Interview) -> None:  # noqa: F811
    assert app.view(talk.folder)["state"] == "not over"
    answer = app.http.post(f"/api/interviews/{talk.folder.name}/grading")
    assert answer.status_code == 409 and "is not over" in answer.json()["error"]
    assert app.http.post("/api/interviews/other/grading").status_code == 404
    other_site = {"origin": "http://example.com"}
    answer = app.http.post(f"/api/interviews/{talk.folder.name}/grading", headers=other_site)
    assert answer.status_code == 403


def _change(file: Path, **values: Any) -> None:
    file.write_text(json.dumps(json.loads(file.read_text("utf-8")) | values), "utf-8")


@pytest.mark.parametrize(
    ("change", "state"),
    [
        (lambda folder: (folder / END_FILE).unlink(), "not over"),
        (lambda folder: (folder / GRADING_FILE).unlink(), "not graded"),
        (lambda folder: _change(folder / GRADING_FILE, ended=None), "grading failed"),
        (lambda folder: (folder / GRADING_FILE).write_text("{", "utf-8"), "grading failed"),
        (lambda folder: (folder / GRADING_FILE).write_text("[]", "utf-8"), "grading failed"),
        (lambda folder: (folder / REPORT_FILE).unlink(), "scoring failed"),
        # It was graded again, but the scores are from before.
        (lambda folder: _change(folder / GRADING_FILE, ended="2027"), "scoring failed"),
        (lambda folder: (folder / SCORES_FILE).unlink(), "scoring failed"),
    ],
)
def test_the_state_follows_the_files(
    app: App, folder: Path, change: Callable[[Path], None], state: str
) -> None:
    assert app.grade(folder)["state"] == "done"
    change(folder)
    view = app.view(folder)
    assert view["state"] == state
    # The results are still right only if nothing but the end of the interview is missing.
    assert (view["report"] is None) == (state != "not over")


def test_an_interview_with_two_moves_for_a_claim_has_no_scores(
    app: App,
    talk: Interview,  # noqa: F811
) -> None:
    ask(talk, "A-c1", "It caches it.")
    talk.finish("user")
    view = app.grade(talk.folder)
    assert view["state"] == "no scores" and "There are no scores" in view["report"]


def test_what_could_not_be_saved_is_named(app: App, talk: Interview) -> None:  # noqa: F811
    talk.finish("user", incomplete=True)
    assert app.view(talk.folder)["state"] == "incomplete"
    view = app.grade(talk.folder)  # the user wants it all the same
    assert view["state"] == "done"
    assert "**The transcript is incomplete:**" in view["report"]


def test_the_report_after_a_crash_says_what_may_be_missing(app: App, talk: Interview) -> None:  # noqa: F811
    talk.finish("crash")
    assert "**The transcript can be incomplete:**" in app.grade(talk.folder)["report"]


def test_a_grade_that_is_rejected_twice_needs_a_new_grading(
    app: App,
    client: Grader,
    folder: Path,
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(grader, "find_quotes", lambda *_: (BAD,))
        view = app.grade(folder)
    assert view["state"] == "rejected" and "PROVISIONAL" in view["report"]
    assert "made again once already" in view["error"]
    asked = len(client.asked)
    assert app.grade(folder) == view
    assert len(client.asked) == asked  # once is all
    assert events(settings, "pipeline.failed") == []

    # What the page says to do.
    for name in (INPUTS_FILE, GRADING_FILE):
        (folder / name).rename(folder.parent / name)
    view = app.view(folder)
    assert (view["state"], view["error"], view["report"]) == ("not graded", None, None)
    assert app.grade(folder)["state"] == "done"


def test_why_rejected_grades_are_not_made_again_is_told(
    app: App, client: Grader, folder: Path
) -> None:
    assert app.grade(folder)["state"] == "done"
    lines = (folder / INPUTS_FILE).read_text("utf-8").splitlines()
    (folder / INPUTS_FILE).write_text("\n".join(lines[1:]), "utf-8")
    _change(folder / GRADING_FILE, model="older")
    _change(folder / SCORES_FILE, graded="before")
    asked = len(client.asked)
    view = app.grade(folder)
    assert view["state"] == "rejected"
    assert "the model, the prompts or the content changed" in view["error"]
    assert len(client.asked) == asked


def test_an_end_that_is_confirmed_after_a_regrade_can_still_mend_the_scores(
    app: App, folder: Path
) -> None:
    assert app.grade(folder)["state"] == "done"
    _change(folder / GRADING_FILE, regraded="2026-12-30T12:00:00Z")
    _change(folder / SCORES_FILE, provisional=True, problems=[{"check": "end"}])
    assert app.view(folder)["state"] == "provisional"
    assert app.grade(folder)["state"] == "done"
