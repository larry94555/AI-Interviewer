"""Rejected grades are made again once, and an interview without a saved end can be confirmed."""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient
from test_gate import talk  # noqa: F401
from test_grader import Grader, ask, graded
from test_interview_store import (  # noqa: F401
    events,
    interview,
    models,
    settings,
    workspace,
)

from interviewer import cli, grader
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.final_scores import FinalScores
from interviewer.gate import SCORES_FILE, run_gate
from interviewer.interview_store import (
    END_FILE,
    TRANSCRIPT_FILE,
    Interview,
    InterviewError,
    load_interview,
)
from interviewer.locks import one_at_a_time
from interviewer.model import ModelError
from interviewer.model_config import ModelConfig
from interviewer.scoring_inputs import (
    GRADING_FILE,
    GRADING_LOCK,
    INPUTS_FILE,
    Evidence,
    load_grading,
    load_inputs,
)

Run = Callable[[str, FakeModelClient], int]


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, interview: Interview) -> Run:  # noqa: F811
    """A command for the interview, with a stand-in for Claude."""

    def run(command: str, client: FakeModelClient) -> int:
        def fake(models: ModelConfig) -> FakeModelClient:  # noqa: F811
            return client

        monkeypatch.setattr(cli, "AgentSdkClient", fake)
        return main([command, str(interview.folder)])

    return run


@pytest.fixture
def folder(talk: Interview, run: Run) -> Path:  # noqa: F811
    """Of an interview with 9 grades: 3 for A-c1, then B-c2, which has no answer, then A-c3."""
    talk.finish("user")
    assert run("grade", Grader()) == 0
    return talk.folder


def change(folder: Path, edit: Callable[[list[dict[str, Any]]], None]) -> bytes:
    """Edit the records, and return the file as it is then."""
    file = folder / INPUTS_FILE
    records = [json.loads(line) for line in file.read_text("utf-8").splitlines()]
    edit(records)
    file.write_text("\n".join(map(json.dumps, records)) + "\n", "utf-8")
    return file.read_bytes()


def bad_quote(records: list[dict[str, Any]]) -> None:
    records[1]["evidence"][0]["end"] -= 1


def saved_scores(folder: Path) -> FinalScores:
    return FinalScores.model_validate_json((folder / SCORES_FILE).read_bytes())


def test_a_bad_quote_is_graded_again(
    folder: Path,
    run: Run,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = change(folder, bad_quote)
    others = [entry for entry in load_inputs(folder) if (entry.move, entry.run) != (1, 2)]
    capsys.readouterr()
    client = Grader(graded("Not met", (4, "Yes")))
    assert run("gate", client) == 0
    # Only that one, and the scores that the grader states.
    assert len(client.asked) == 2 and "Statement A-c1" in client.asked[0]
    records = load_inputs(folder)
    assert [entry for entry in records if (entry.move, entry.run) != (1, 2)] == others
    assert (records[1].grade, records[1].evidence[0].quote) == ("Not met", "Yes")

    scores = saved_scores(folder)
    assert (scores.provisional, scores.problems) == (False, ())
    assert scores.claims[0].runs == ("Met", "Not met", "Met")
    assert scores.graded
    grading = load_grading(folder)
    assert grading and grading.regraded and grading.ended == scores.graded
    assert grading.regraded < scores.graded

    output = capsys.readouterr().out
    assert "line 2, claim A-c1, run 2: quote 1 is not what turn 4 has" in output
    assert "The checks again, with the new grades:" in output
    assert "PROVISIONAL" not in output
    # What was rejected is still there.
    (event,) = events(settings, "grade.regrade")
    assert (event["rejected"], event["kept"]) == (1, 8)
    assert (folder / event["copy"]).read_bytes() == before


def test_a_grade_that_is_rejected_again_leaves_the_scores_provisional(
    folder: Path,
    run: Run,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    change(folder, bad_quote)
    wrong = Evidence(turn=2, start=0, end=2, quote="no")
    monkeypatch.setattr(grader, "find_quotes", lambda *_: (wrong,))
    assert run("gate", Grader()) == 1
    scores = saved_scores(folder)
    assert scores.provisional
    assert [claim.claim_id for claim in scores.claims] == ["B-c2", "A-c3"]
    record, claim = scores.problems
    assert (record.check, record.line, record.claim_id, record.run) == ("quotes", 2, "A-c1", 2)
    assert record.reason == "quote 1 is not what turn 2 has at characters 0 to 2"
    assert claim.check == "runs" and "missing: 2;" in claim.reason
    output, error = capsys.readouterr()
    assert "PROVISIONAL scores" in output and "To have all of it graded again" in output
    assert "are provisional. Problems: 2" in error

    # Once is all: no more of the plan is used, however often the gate runs.
    client = Grader()
    assert run("gate", client) == 1
    assert client.asked == []
    assert "were made again once already" in capsys.readouterr().out
    assert saved_scores(folder) == scores


def _no_unanswered(records: list[dict[str, Any]]) -> None:
    del records[3:6]


def _one_run_twice(records: list[dict[str, Any]]) -> None:
    records.append(records[0] | {"grade": "Not met"})


def _damaged(records: list[dict[str, Any]]) -> None:
    records[8] = {}


def _one_too_many(records: list[dict[str, Any]]) -> None:
    records.append(records[0] | {"run": 4})


@pytest.mark.parametrize(
    ("edit", "calls"),
    [(_no_unanswered, 1), (_one_run_twice, 2), (_damaged, 2), (_one_too_many, 1)],
)
def test_whatever_is_missing_or_too_many_is_mended(
    folder: Path, run: Run, edit: Callable[[list[dict[str, Any]]], None], calls: int
) -> None:
    right = load_inputs(folder)
    change(folder, edit)
    client = Grader()
    assert run("gate", client) == 0
    assert len(client.asked) == calls  # one is for the stated scores
    assert [(entry.move, entry.run, entry.grade) for entry in load_inputs(folder)] == [
        (entry.move, entry.run, entry.grade) for entry in right
    ]
    assert not saved_scores(folder).provisional


def test_a_regrade_that_stops_can_be_finished(
    folder: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    change(folder, bad_quote)
    assert run("gate", Grader(ModelError("no answer"))) == 1
    output, error = capsys.readouterr()
    assert "run `interviewer grade` for the rest" in output and "no answer" in error
    assert saved_scores(folder).provisional
    client = Grader()
    assert run("grade", client) == 0
    assert len(client.asked) == 2
    assert "graded already" not in capsys.readouterr().out
    client = Grader()
    assert run("gate", client) == 0
    assert client.asked == []
    assert not saved_scores(folder).provisional


def _two_bad_quotes(records: list[dict[str, Any]]) -> None:
    bad_quote(records)  # of A-c1
    records[7]["evidence"][0]["end"] -= 1  # of A-c3, in the same run


@pytest.mark.parametrize(
    ("script", "ungraded"),
    [
        # The first is made again, then the second fails.
        ((graded("Met", (4, "caches it")), ModelError("no answer")), ["A-c3"]),
        # Both are made again, then the stated scores fail.
        ((graded("Met", (4, "caches it")), graded("Met", (9, "caches it")), ModelError("no")), []),
    ],
)
def test_the_scores_fit_the_grades_when_a_regrade_stops(
    folder: Path, run: Run, script: tuple[dict[str, Any] | Exception, ...], ungraded: list[str]
) -> None:
    change(folder, _two_bad_quotes)
    assert run("gate", Grader(*script)) == 1
    scores = saved_scores(folder)
    assert scores.provisional and scores.graded is None
    usable = [claim for claim in ("A-c1", "B-c2", "A-c3") if claim not in ungraded]
    assert [claim.claim_id for claim in scores.claims] == usable
    # No line of the file as it was before.
    checks = ["runs"] * len(ungraded) + ["grading"]
    assert [(entry.check, entry.line) for entry in scores.problems] == [(c, None) for c in checks]
    assert "run `interviewer grade` for the rest" in scores.problems[-1].reason

    # The gate again, before the rest is graded: the same, and nothing is retried.
    client = Grader()
    assert run("gate", client) == 1
    assert client.asked == [] and saved_scores(folder) == scores

    client = Grader()
    assert run("grade", client) == 0
    assert len(client.asked) == len(ungraded) + 1
    assert run("gate", Grader()) == 0
    scores = saved_scores(folder)
    assert not scores.provisional and scores.graded and len(scores.claims) == 3


def _other_interview(folder: Path) -> None:
    change(folder, lambda records: records[0].update(interview="other"))


def _other_model(folder: Path) -> None:
    file = folder / GRADING_FILE
    file.write_text(json.dumps(json.loads(file.read_text("utf-8")) | {"model": "older"}), "utf-8")


def _no_end(folder: Path) -> None:
    (folder / END_FILE).unlink()


@pytest.mark.parametrize(
    ("spoil", "why"),
    [
        (_other_interview, "Was this folder renamed?"),
        (_other_model, "because the model, the prompts or the content changed"),
        (_no_end, "confirm that with `interviewer end`"),
    ],
)
def test_nothing_is_graded_again_if_that_would_not_help(
    folder: Path,
    run: Run,
    capsys: pytest.CaptureFixture[str],
    spoil: Callable[[Path], None],
    why: str,
) -> None:
    change(folder, bad_quote)
    spoil(folder)
    before = (folder / INPUTS_FILE).read_bytes()
    client = Grader()
    assert run("gate", client) == 1
    assert client.asked == []
    assert why in capsys.readouterr().out
    assert (folder / INPUTS_FILE).read_bytes() == before
    assert saved_scores(folder).provisional


def _graded_later(folder: Path) -> None:
    file = folder / GRADING_FILE
    changed = json.loads(file.read_text("utf-8")) | {"ended": "2026-12-30T12:00:00Z"}
    file.write_text(json.dumps(changed), "utf-8")


def _corrected_by_hand(folder: Path) -> None:
    def correct(records: list[dict[str, Any]]) -> None:
        records[1]["evidence"][0]["end"] += 1

    change(folder, correct)


@pytest.mark.parametrize("edit", [_graded_later, _corrected_by_hand])
def test_grades_that_changed_since_the_check_are_not_touched(
    folder: Path,
    edit: Callable[[Path], None],
    settings: Settings,  # noqa: F811
    models: ModelConfig,  # noqa: F811
) -> None:
    change(folder, bad_quote)
    result = run_gate(folder)
    edit(folder)
    before = (folder / INPUTS_FILE).read_bytes()
    client = Grader()
    with pytest.raises(InterviewError, match="were changed meanwhile"):
        asyncio.run(grader.regrade(client, models, settings, folder, result))
    assert client.asked == []
    assert (folder / INPUTS_FILE).read_bytes() == before
    assert list(folder.glob("scoring_inputs-*")) == []


def test_the_gate_waits_for_a_grading(
    folder: Path,
    run: Run,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run("gate", Grader()) == 0
    scores = saved_scores(folder)
    monkeypatch.setattr("interviewer.locks.LOCK_SECONDS", 0.05)
    with one_at_a_time(folder.parent / GRADING_LOCK):
        assert run("gate", Grader()) == 1
    assert "Another interview is being graded" in capsys.readouterr().err
    assert saved_scores(folder) == scores


def test_a_copy_that_cannot_be_made_stops_the_regrade(
    folder: Path,
    run: Run,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = change(folder, bad_quote)

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", full)
    assert run("gate", Grader()) == 1
    assert "No space left on device" in capsys.readouterr().err
    assert (folder / INPUTS_FILE).read_bytes() == before


@pytest.mark.parametrize("left_open", [False, True])
def test_after_a_crash_the_person_confirms_that_it_is_over(
    talk: Interview,  # noqa: F811
    run: Run,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    left_open: bool,
) -> None:
    if left_open:
        ask(talk, "B-c1")
    folder = talk.folder
    with (folder / TRANSCRIPT_FILE).open("ab") as file:
        file.write(b'{"number":')  # the app crashed while it saved a turn
    assert run("grade", Grader()) == 0
    assert run("gate", Grader()) == 1
    provisional = saved_scores(folder)
    assert [problem.check for problem in provisional.problems] == ["end"]

    monkeypatch.setattr("builtins.input", lambda _: " Yes ")
    assert run("end", Grader()) == 0
    output = capsys.readouterr().out
    assert f"Turns saved: {len(talk.turns)}, the last one: " in output
    assert ("Claim B-c1 was left open" in output) == left_open
    end = load_interview(folder).end
    assert end and (end.reason, end.left_open) == ("crash", "B-c1" if left_open else None)

    client = Grader()
    assert run("gate", client) == 0
    assert client.asked == []
    scores = saved_scores(folder)
    # Nothing but the end was wrong, so all claims counted already.
    assert scores == provisional.model_copy(update={"provisional": False, "problems": ()})

    assert run("end", Grader()) == 1
    assert "is over already" in capsys.readouterr().err


@pytest.mark.parametrize("answer", ["", "no", None])
def test_without_a_yes_the_interview_is_not_ended(
    interview: Interview,  # noqa: F811
    run: Run,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    answer: str | None,
) -> None:
    def typed(_: str) -> str:
        if answer is None:
            raise EOFError
        return answer

    monkeypatch.setattr("builtins.input", typed)
    assert run("end", Grader()) == 1
    output, error = capsys.readouterr()
    assert "Turns saved: 0, the last one: none" in output and "Not confirmed" in error
    assert not (interview.folder / END_FILE).exists()
