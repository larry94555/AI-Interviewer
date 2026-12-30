"""The scoring gate: records that do not fit their interview are rejected, each with the reason."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from test_grader import Grade, Grader, ask, grade, say, silence  # noqa: F401
from test_interview_store import (  # noqa: F401
    events,
    interview,
    models,
    settings,
    workspace,
)

from interviewer import gate
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.final_scores import FinalScores
from interviewer.gate import SCORES_FILE, GateResult, check_records, check_runs, run_gate
from interviewer.interview_store import END_FILE, Interview, InterviewError, load_interview
from interviewer.policy import Move
from interviewer.scoring_inputs import GRADING_FILE, INPUTS_FILE, asked_claims
from interviewer.tree import TopicTree, synthetic_tree, topic_weights

QUOTE = {"turn": 2, "start": 3, "end": 12, "quote": "caches it"}


def quoting(**changes: Any) -> dict[str, Any]:
    return {"evidence": [QUOTE | changes]}


@pytest.fixture
def talk(interview: Interview) -> Interview:  # noqa: F811
    """Move 1 has the answers 2 and 4, move 2 a silence and move 3 the answer 9."""
    ask(interview, "A-c1", "It caches it.", "Yes, it caches it.")
    ask(interview, "B-c2")
    silence(interview)
    ask(interview, "A-c3", "It caches it.")
    return interview


def record(interview: Interview, move: int = 1, /, **changes: Any) -> dict[str, Any]:  # noqa: F811
    """The right record of this move, with changes."""
    asked = next(claim for claim in asked_claims(interview) if claim.move.number == move)
    answers = [turn.number for turn in asked.answers]
    return {
        "interview": interview.folder.name,
        "move": move,
        "topic_id": asked.move.topic_id,
        "claim_id": asked.move.claim_id,
        "question_turn": asked.question.number,
        "answer_turns": answers,
        "run": 1,
        "grade": "Met" if answers else "Not answered",
        "evidence": [QUOTE | {"turn": answers[0]}] if answers else [],
    } | changes


def check(interview: Interview, *records: dict[str, Any]) -> GateResult:  # noqa: F811
    return check_records(interview, [json.dumps(entry).encode() for entry in records])


def counts(result: GateResult) -> dict[str, tuple[int, int]]:
    return {check.name: (check.passed, check.failed) for check in result.checks}


def test_right_records_pass(talk: Interview) -> None:
    talk.finish("user")
    # An answer about something else is Not answered too.
    unclear = record(talk, 3, grade="Not answered")
    result = check(talk, record(talk, 1), record(talk, 2), unclear)
    assert result.failures == ()
    assert [entry.move for entry in result.records] == [1, 2, 3]
    assert counts(result) == {
        "schema": (3, 0),
        "end": (1, 0),
        "policy": (1, 0),
        "weights": (1, 0),
        "ids": (3, 0),
        "left open": (3, 0),
        "question": (3, 0),
        "answers": (3, 0),
        "quotes": (3, 0),
    }


@pytest.mark.parametrize(
    ("move", "changes", "name", "reason"),
    [
        (1, {"grade": "Great"}, "schema", "grade: Input should be"),
        (1, {"move": "1"}, "schema", "move: Input should be a valid integer"),
        (1, {"score": 1}, "schema", "score: Extra inputs are not permitted"),
        (1, {"interview": "other"}, "ids", "it is of the interview other, but this folder is"),
        (1, {"claim_id": "A-c99"}, "ids", "the topic tree has no claim A-c99"),
        (1, {"topic_id": "Z"}, "ids", "the topic tree has no topic Z"),
        (1, {"topic_id": "B"}, "ids", "claim A-c1 is of topic A, not B"),
        (1, {"move": 0}, "question", "the policy log has no move 0"),
        (1, {"move": 4}, "question", "the policy log has no move 4"),
        (1, {"claim_id": "A-c2"}, "question", "move 1 asked about claim A-c1 of topic A, not"),
        (1, {"move": 3}, "question", "move 3 asked about claim A-c3 of topic A, not"),
        (1, {"question_turn": 99}, "question", "the transcript has no turn 99"),
        (1, {"question_turn": 3}, "question", "the question of move 1 is turn 1, not 3"),
        (1, {"answer_turns": [2, 0, 99]}, "answers", "the transcript has no turn 0, 99"),
        (1, {"answer_turns": [2, 4, 9]}, "answers", "are 2, 4, but the record has 2, 4, 9"),
        (1, {"answer_turns": [2, 3, 4]}, "answers", "are 2, 4, but the record has 2, 3, 4"),
        (1, {"answer_turns": [4]}, "answers", "are 2, 4, but the record has 4"),
        (1, {"answer_turns": [4, 2]}, "answers", "are 2, 4, but the record has 4, 2"),
        (1, {"answer_turns": []}, "answers", "are 2, 4, but the record has none"),
        (2, {"answer_turns": [7]}, "answers", "are none, but the record has 7"),
        (2, {"grade": "Met"}, "answers", "said nothing about this claim, so it cannot be Met"),
        (2, {"evidence": [QUOTE]}, "answers", "so there can be no quote"),
        (1, {"evidence": []}, "quotes", "it is Met, but no quote shows why"),
        (1, {"grade": "Partially met", "evidence": []}, "quotes", "it is Partially met, but no"),
        (1, {"grade": "Not met", "evidence": []}, "quotes", "it is Not met, but no quote"),
        (1, {"grade": "Not answered", "evidence": []}, "quotes", "it is Not answered, but no"),
        # Shifted, of the other answer, of another claim, of the interviewer and of nobody.
        (1, quoting(start=4, end=13), "quotes", "quote 1 is not what turn 2 has at characters 4"),
        (1, quoting(turn=4), "quotes", "quote 1 is not what turn 4 has at characters 3 to 12"),
        (1, quoting(turn=9), "quotes", "quote 1 is from turn 9, but the person's turns about"),
        (1, quoting(turn=3), "quotes", "quote 1 is from turn 3, but the person's turns about"),
        (1, quoting(turn=0), "quotes", "quote 1 is from turn 0, but the person's turns about"),
        (1, quoting(quote="Caches it"), "quotes", "quote 1 is not what turn 2 has"),
        (1, quoting(start=-10, end=-1), "quotes", "turn 2 has no characters -10 to -1"),
        (1, quoting(end=99), "quotes", "quote 1: turn 2 has no characters 3 to 99"),
        (1, quoting(end=3, quote=""), "quotes", "quote 1: turn 2 has no characters 3 to 3"),
        (1, quoting(start=2, end=3, quote=" "), "quotes", "quote 1 has no words"),
        # One right quote does not make up for a wrong one, whatever the grade.
        (1, {"evidence": [QUOTE, QUOTE | {"end": 11}]}, "quotes", "quote 2 is not what turn 2"),
        (1, {"grade": "Not met"} | quoting(end=11), "quotes", "quote 1 is not what turn 2 has"),
    ],
)
def test_a_wrong_record_is_rejected_with_its_reason(
    talk: Interview, move: int, changes: dict[str, Any], name: str, reason: str
) -> None:
    good = record(talk, 3)
    talk.finish("user")
    result = check(talk, record(talk, move, **changes), good)
    (failure,) = result.failures
    assert (failure.check, failure.line) == (name, 1)
    assert reason in failure.reason
    assert (failure.record is None) == (name == "schema")
    # The other one is kept, and the checks after that one do not count it any more.
    assert [entry.move for entry in result.records] == [3]
    assert counts(result)[name] == (1, 1)
    assert counts(result)["quotes"] == ((1, 1) if name == "quotes" else (1, 0))


def test_quotes_can_come_from_several_answers(talk: Interview) -> None:
    talk.finish("user")
    second = {"turn": 4, "start": 8, "end": 17, "quote": "caches it"}
    result = check(talk, record(talk, evidence=[second, QUOTE]))
    assert result.failures == ()


@pytest.mark.parametrize(
    ("end", "reason"), [(12, None), (11, "quote 1: turn 11 has no characters 3 to 12")]
)
def test_a_quote_ends_where_the_person_was_interrupted(
    talk: Interview, end: int, reason: str | None
) -> None:
    talk.add_move(Move("B", "B-c1", "test"))
    say(talk, "interviewer", "What about it?")
    say(talk, "user", "It caches it, and more.", cut=end)
    talk.finish("user")
    result = check(talk, record(talk, 4, **quoting(turn=11)))
    assert [failure.reason for failure in result.failures] == ([reason] if reason else [])


@pytest.mark.parametrize(
    ("runs", "missing", "surplus"),
    [
        ((1, 2), (3,), ()),
        ((), (1, 2, 3), ()),
        ((1, 2, 2), (3,), (2,)),
        ((1, 2, 3, 3), (), (3,)),
        ((1, 2, 4), (3,), (4,)),
        ((0, 1, 2, 3), (), (0,)),
    ],
)
def test_every_claim_needs_each_run_once(
    talk: Interview, runs: tuple[int, ...], missing: tuple[int, ...], surplus: tuple[int, ...]
) -> None:
    ask(talk, "B-c1")  # left open, so it needs none
    talk.finish("user")
    others = [record(talk, move, run=run) for move in (2, 3) for run in (3, 1, 2)]
    result = check(talk, *others, *(record(talk, run=run) for run in runs))
    assert result.failures == ()
    result = check_runs(talk, result, 3)
    (failure,) = result.failures
    assert (failure.check, failure.line, failure.record) == ("runs", None, None)
    assert "claim A-c1 needs one valid record of each of the runs 1, 2, 3; " in failure.reason
    assert counts(result)["runs"] == (2, 1)
    first, *rest = result.claims
    assert (first.move, first.claim_id, first.complete) == (1, "A-c1", False)
    assert (first.missing, first.surplus) == (missing, surplus)
    assert [entry.run for entry in first.records] == list(runs)
    assert [(claim.claim_id, claim.complete) for claim in rest] == [("B-c2", True), ("A-c3", True)]


@pytest.mark.parametrize("wrong", [{"interview": "other"}, {"move": 3}, {"evidence": []}])
def test_a_claim_with_a_rejected_run_cannot_be_combined(
    talk: Interview, wrong: dict[str, Any]
) -> None:
    talk.finish("user")
    others = [record(talk, move, run=run) for move in (2, 3) for run in (1, 2, 3)]
    third = record(talk, run=3) | wrong
    result = check(talk, record(talk, run=1), record(talk, run=2), third, *others)
    result = check_runs(talk, result, 3)
    assert [failure.check for failure in result.failures][1:] == ["runs"]
    assert counts(result)["runs"] == (2, 1)
    first, *rest = result.claims
    assert (first.complete, first.missing, first.surplus) == (False, (3,), ())
    assert all(claim.complete for claim in rest)


@pytest.mark.parametrize("levels", [1, 2, 3, 4])
def test_the_weights_of_a_right_tree_add_up(talk: Interview, levels: int) -> None:
    talk.finish("user")
    for seed in range(20):
        talk.tree = synthetic_tree(seed, levels)
        assert counts(check(talk))["weights"] == (1, 0)


def _same_topic_twice(tree: TopicTree) -> TopicTree:
    return tree.model_copy(update={"topics": (*tree.topics, tree.topics[0])})


def _same_claim_twice(tree: TopicTree) -> TopicTree:
    first, second, *rest = tree.topics
    second = second.model_copy(update={"claims": (*second.claims, first.claims[0])})
    return tree.model_copy(update={"topics": (first, second, *rest)})


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda tree: tree.model_copy(update={"level_shares": (80, 19)}), "adds to 99, must be"),
        (lambda tree: tree.model_copy(update={"level_shares": (100,)}), "but the tree has 2"),
        (_same_topic_twice, "the topic tree has more than one place for: A, A-c1, "),
        (_same_claim_twice, "the topic tree has more than one place for: A-c1"),
    ],
)
def test_weights_that_do_not_add_up_are_a_problem(
    talk: Interview, change: Callable[[TopicTree], TopicTree], reason: str
) -> None:
    good = record(talk)
    talk.finish("user")
    talk.tree = change(talk.tree)
    result = check(talk, good)
    (failure,) = [failure for failure in result.failures if failure.check == "weights"]
    assert (failure.line, failure.record) == (None, None)
    assert reason in failure.reason
    assert counts(result)["weights"] == (0, 1)


def test_topics_that_do_not_get_all_points_of_a_level_are_a_problem(
    talk: Interview, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The app never works them out like that, so this stands in for a mistake in it.
    monkeypatch.setattr(gate, "topic_weights", lambda tree: topic_weights(tree)[:-1])
    talk.finish("user")
    (failure,) = check(talk).failures
    assert failure.check == "weights"
    assert failure.reason == "the topics have 18.33333333 points of level 2, must be 20"


def test_a_damaged_line_is_named_and_the_others_are_kept(talk: Interview) -> None:
    talk.finish("user")
    good = json.dumps(record(talk)).encode()
    result = check_records(talk, [good, b'{"interview"', b"\xff", b"", good, b""])
    assert [(failure.check, failure.line) for failure in result.failures] == [
        ("schema", 2),
        ("schema", 3),
    ]
    assert len(result.records) == 2


@pytest.mark.parametrize("saved_question", [True, False])
def test_a_record_for_a_claim_left_open_is_rejected(talk: Interview, saved_question: bool) -> None:
    talk.add_move(Move("B", "B-c1", "test"))
    if saved_question:
        say(talk, "interviewer", "What about it?")
    talk.finish("user")
    for_it = {"move": 4, "topic_id": "B", "claim_id": "B-c1", "question_turn": 10}
    result = check(talk, record(talk), record(talk, 2, **for_it))
    (failure,) = result.failures
    assert (failure.check, failure.line) == ("left open", 2)
    assert failure.reason == "claim B-c1 was left open, so it counts as not asked"
    assert counts(result)["end"] == (1, 0)


@pytest.mark.parametrize("answers", [(), ("It caches it.",)])
def test_a_claim_that_was_asked_twice_is_a_problem(
    talk: Interview, answers: tuple[str, ...]
) -> None:
    ask(talk, "A-c1", *answers)  # the policy never does that, but a damaged log could say so
    talk.finish("user")
    (failure,) = check(talk, record(talk)).failures
    assert (failure.check, failure.line, failure.record) == ("policy", None, None)
    assert failure.reason == "the policy log has more than one move for: A-c1"


@pytest.mark.parametrize(
    ("last_answered", "saved", "reason"),
    [
        (True, "A-c3", "is A-c3 by the saved end of the interview, but none by the transcript"),
        (False, None, "is none by the saved end of the interview, but B-c1 by the transcript"),
        (False, "A-c1", "is A-c1 by the saved end of the interview, but B-c1 by the transcript"),
    ],
)
def test_the_saved_end_and_the_transcript_must_agree(
    talk: Interview, last_answered: bool, saved: str | None, reason: str
) -> None:
    if not last_answered:
        ask(talk, "B-c1")
    end = talk.finish("user")
    talk.end = end.model_copy(update={"left_open": saved})
    result = check(talk, record(talk))
    (failure,) = result.failures
    assert (failure.check, failure.line, failure.record) == ("end", None, None)
    assert reason in failure.reason
    assert counts(result)["end"] == (0, 1)
    assert len(result.records) == 1


@pytest.mark.parametrize("last_answered", [True, False])
def test_without_a_saved_end_nothing_confirms_that_it_is_over(
    talk: Interview, last_answered: bool
) -> None:
    if not last_answered:
        ask(talk, "B-c1")
    (failure,) = check(talk).failures
    assert failure.check == "end" and "how it ended is not saved" in failure.reason


@pytest.mark.parametrize("kind", ["Silence prompt", "Follow up", "Rephrase"])
def test_only_a_first_question_counts_as_the_question(talk: Interview, kind: str) -> None:
    file = talk.folder / "transcript.jsonl"
    first, second, third, *rest = map(json.loads, file.read_text("utf-8").splitlines())
    first["interrupted_at"] = 4
    third["kind"] = kind
    lines = [json.dumps(turn) for turn in (first, second, third, *rest)]
    file.write_text("\n".join(lines) + "\n", "utf-8")
    with pytest.raises(InterviewError, match="no question for move 1"):
        check_records(load_interview(talk.folder), [])


def test_the_command_checks_what_the_grader_wrote(
    talk: Interview,
    grade: Grade,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask(talk, "B-c1")
    talk.finish("user")
    assert grade(Grader()) == 0
    capsys.readouterr()
    assert main(["gate", str(talk.folder)]) == 0
    output = capsys.readouterr().out
    assert "answers            9         0\n" in output
    assert "quotes             9         0\n" in output
    assert "runs               3         0\n" in output
    assert "OK: 9 records\n" in output
    # A and B have 20 points each. A-c1 and A-c3 are Met, and B-c2 is Not answered.
    assert "Mastery Score: 20.00\n" in output
    assert "Weight reached: 40.00 of 100 points (2 of 16 topics)\n" in output
    assert run_gate(talk.folder) == run_gate(talk.folder)

    file = talk.folder / INPUTS_FILE
    assert (talk.folder / SCORES_FILE).exists()
    first, *rest = file.read_text("utf-8").split("\n")
    wrong = json.dumps(json.loads(first) | {"answer_turns": [2]})
    file.write_text("\n".join([wrong, "{}", *rest[1:]]), "utf-8")
    (talk.folder / END_FILE).unlink()
    before = len(events(settings, "gate.check"))
    assert main(["gate", str(talk.folder)]) == 1
    output, error = capsys.readouterr()
    assert (
        f"{INPUTS_FILE}, line 1, claim A-c1, run 1: the person's turns about this claim are 2, 4, "
        "but the record has 2\n"
    ) in output
    assert f"{INPUTS_FILE}, line 2: it is damaged:" in output
    assert "The interview: how it ended is not saved" in output
    assert (
        "The interview: claim A-c1 needs one valid record of each of the runs 1, 2, 3; "
        "missing: 1, 2; too many: none\n"
    ) in output
    # Not the scores of the grades from before, but of the claims that still have all their runs.
    assert "PROVISIONAL scores" in output
    assert "Claims left out, without a usable grade: 1 of 3\n" in output
    assert "are provisional. Problems: 4\n" in error
    scores = FinalScores.model_validate_json((talk.folder / SCORES_FILE).read_bytes())
    assert scores.provisional and [claim.claim_id for claim in scores.claims] == ["B-c2", "A-c3"]
    assert [(entry.check, entry.line, entry.claim_id, entry.run) for entry in scores.problems] == [
        ("schema", 2, None, None),
        ("end", None, None, None),
        ("answers", 1, "A-c1", 1),
        ("runs", None, "A-c1", None),
    ]
    assert scores.problems[2].reason.endswith("are 2, 4, but the record has 2")
    failed = events(settings, "gate.failed_record")
    assert [(event["check"], event["line"]) for event in failed][:2] == [
        ("schema", 2),
        ("end", None),
    ]
    assert events(settings, "gate.scores")[-1]["provisional"] is True
    logged = [
        (event["name"], event["passed"], event["failed"])
        for event in events(settings, "gate.check")[before:]
    ]
    assert logged == [
        ("schema", 8, 1),
        ("end", 0, 1),
        ("policy", 1, 0),
        ("weights", 1, 0),
        ("ids", 8, 0),
        ("left open", 8, 0),
        ("question", 8, 0),
        ("answers", 7, 1),
        ("quotes", 7, 0),
        ("runs", 2, 1),
        ("grading", 1, 0),
    ]


def _change_grading(folder: Path, **changes: Any) -> None:
    file = folder / GRADING_FILE
    file.write_text(json.dumps(json.loads(file.read_text("utf-8")) | changes), "utf-8")


def _not_finished(folder: Path) -> None:
    _change_grading(folder, ended=None)


def _no_runs(folder: Path) -> None:
    _change_grading(folder, runs=0)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda folder: (folder / GRADING_FILE).unlink(), "is not graded yet"),
        (_not_finished, "is not finished"),
        (_no_runs, "runs: Input should be greater than 0"),
        (lambda folder: (folder / INPUTS_FILE).unlink(), "cannot read it"),
    ],
)
def test_there_is_nothing_to_check_yet(
    talk: Interview,
    grade: Grade,  # noqa: F811
    change: Callable[[Path], None],
    problem: str,
) -> None:
    assert grade(Grader()) == 0
    change(talk.folder)
    with pytest.raises(InterviewError, match=problem):
        run_gate(talk.folder)


def test_an_interview_that_went_on_must_be_graded_again(
    talk: Interview,
    grade: Grade,  # noqa: F811
) -> None:
    assert grade(Grader()) == 0
    ask(talk, "B-c1", "It caches it.")
    with pytest.raises(InterviewError, match="had 9 turns when it was graded, and has 11 now"):
        run_gate(talk.folder)
