"""The final scores: the runs combined, the calculation with all its steps, and the cross check."""

import json
import math
from collections.abc import Callable
from itertools import permutations
from pathlib import Path
from typing import Any

import pytest
from test_gate import record, talk  # noqa: F401
from test_grader import SCORES, Grader, ask, grade, graded, silence  # noqa: F401
from test_grader import Grade as RunGrader
from test_interview_store import (  # noqa: F401
    START,
    events,
    interview,
    models,
    settings,
    workspace,
)

from interviewer import gate
from interviewer.accuracy import PRIORS, ScoringSnapshot, sample_chance
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.final_scores import (
    ClaimGrade,
    FinalScores,
    GradingConfidence,
    combine_runs,
    final_scores,
)
from interviewer.gate import SCORES_FILE, run_gate
from interviewer.interview_store import (
    INFO_FILE,
    POLICY_FILE,
    TRANSCRIPT_FILE,
    Interview,
    InterviewError,
)
from interviewer.report import REPORT_FILE
from interviewer.score import Grade
from interviewer.scoring_inputs import GRADING_FILE, INPUTS_FILE, ScoringInput, StatedScores
from interviewer.tree import TreeError
from interviewer.tree_edit import TREE_FILE


def combined(claim_id: str, *grades: Grade, answer_turns: tuple[int, ...] = (2,)) -> ClaimGrade:
    return combine_runs(
        ScoringInput(
            interview="test",
            move=1,
            topic_id=claim_id.partition("-")[0],
            claim_id=claim_id,
            question_turn=1,
            answer_turns=answer_turns,
            run=run,
            grade=given,
            evidence=(),
        )
        for run, given in enumerate(grades, start=1)
    )


def scores_of(
    interview: Interview,  # noqa: F811
    *claims: ClaimGrade,
    stated: StatedScores | None = None,
) -> FinalScores:
    return final_scores(interview, claims, START, stated)


@pytest.mark.parametrize(
    ("runs", "counts_as", "agreement", "needs_review", "value"),
    [
        (("Met", "Met", "Met"), "Met", 1, False, 1),
        (("Met", "Met", "Not met"), "Met", 2 / 3, False, 1),
        (("Partially met", "Not met", "Not met"), "Not met", 2 / 3, False, 0),
        (("Not answered", "Not answered", "Met"), "Not answered", 2 / 3, False, 0),
        (("Met", "Partially met", "Not met"), "Partially met", 1 / 3, True, 0.5),
        (("Met", "Partially met", "Not answered"), "Partially met", 1 / 3, True, 0.5),
        (("Met", "Not met", "Not answered"), "Not met", 1 / 3, True, 0),
        (("Not met",), "Not met", 1, False, 0),
        # Half is no majority, and of two in the middle the lower one counts.
        (("Met", "Partially met"), "Partially met", 1 / 2, True, 0.5),
        (("Met", "Met", "Met", "Not met", "Not met"), "Met", 3 / 5, False, 1),
    ],
)
def test_the_majority_counts_or_else_the_median(
    runs: tuple[Grade, ...], counts_as: Grade, agreement: float, needs_review: bool, value: float
) -> None:
    for order in permutations(runs):
        claim = combined("A-c1", *order)
        assert claim.runs == order
        assert (claim.grade, claim.needs_review, claim.value) == (counts_as, needs_review, value)
        assert claim.agreement == pytest.approx(agreement)


def test_the_runs_are_in_their_order_however_they_were_saved(talk: Interview) -> None:  # noqa: F811
    grades = {3: "Not met", 1: "Met", 2: "Partially met"}
    records = [
        ScoringInput.model_validate_json(json.dumps(record(talk, run=run, grade=given)))
        for run, given in grades.items()
    ]
    assert combine_runs(records).runs == ("Met", "Partially met", "Not met")


def test_every_step_of_the_calculation_is_there(interview: Interview) -> None:  # noqa: F811
    result = scores_of(
        interview,
        combined("A-c1", "Met", "Met", "Met"),
        combined("A-c2", "Met", "Partially met", "Not met"),
        combined("A-c3", "Not answered", "Not answered", "Not answered"),
        combined("B-c1", "Met", "Met", "Met"),
    )
    a, b = (topic for topic in result.topics if topic.topic_id in ("A", "B"))
    assert (a.topic_id, a.level, a.asked) == ("A", 1, 3)
    assert (a.not_met, a.partially_met, a.met, a.sum_of_grades, a.score) == (1, 1, 1, 1.5, 0.5)
    assert a.earned == pytest.approx(a.points / 2)
    assert (b.asked, b.sum_of_grades, b.score, b.earned) == (1, 1, 1, b.points)
    for topic in result.topics:
        if topic in (a, b):
            continue  # the others were not reached
        assert (topic.asked, topic.score, topic.earned, topic.accuracy) == (0, 0, 0, None)
    assert math.fsum(topic.points for topic in result.topics) == pytest.approx(100)

    # From the numbers of the topics alone, as in a spreadsheet.
    mastery = sum(topic.points * topic.sum_of_grades / topic.asked for topic in (a, b))
    assert result.exact_mastery == pytest.approx(mastery)
    assert result.mastery == pytest.approx(mastery, abs=0.005001)
    snapshot = ScoringSnapshot(**result.snapshot.model_dump())
    prior = PRIORS[snapshot.priors][1]
    chances = []
    for topic in (a, b):
        step = topic.accuracy
        assert step and not step.certain
        assert step.prior == (prior.not_met, prior.partially_met, prior.met)
        counts = (topic.not_met, topic.partially_met, topic.met)
        assert step.raw_chance == sample_chance(counts, topic.pool_size, 1, snapshot)
        assert step.chance != step.raw_chance  # the calibration
        chances.append(step.chance)
    sure = 100 * (a.points * chances[0] + b.points * chances[1]) / (a.points + b.points)
    assert result.exact_accuracy == pytest.approx(sure)
    assert result.accuracy == pytest.approx(sure, abs=0.005001)
    assert result.weight_reached == pytest.approx(a.points + b.points, abs=0.005001)


def test_split_runs_lower_the_grading_confidence_and_no_score(
    interview: Interview,  # noqa: F811
) -> None:
    other = combined("B-c1", "Met", "Met", "Met")
    sure = scores_of(
        interview, combined("A-c1", "Partially met", "Partially met", "Partially met"), other
    )
    assert sure.grading_confidence == GradingConfidence(claims=2, agreement=1, no_majority=0)
    split = scores_of(interview, combined("A-c1", "Partially met", "Partially met", "Met"), other)
    confidence = split.grading_confidence
    assert confidence.agreement == pytest.approx(5 / 6) and confidence.no_majority == 0
    none = scores_of(interview, combined("A-c1", "Not met", "Partially met", "Met"), other)
    confidence = none.grading_confidence
    assert confidence.agreement == pytest.approx(2 / 3) and confidence.no_majority == 0.5
    # The grade that counts is the same in all three, so the scores are too.
    assert sure.accuracy < 100
    for result in (split, none):
        assert (result.exact_mastery, result.exact_accuracy) == (
            sure.exact_mastery,
            sure.exact_accuracy,
        )


def test_grades_that_nothing_can_disagree_with_say_nothing_about_the_grader(
    interview: Interview,  # noqa: F811
) -> None:
    silent = combined("A-c1", "Not answered", "Not answered", "Not answered", answer_turns=())
    assert not silent.by_grader
    unknown = GradingConfidence(claims=0, agreement=None, no_majority=None)
    for claims in ([], [silent], [combined("A-c2", "Met")]):
        assert scores_of(interview, *claims).grading_confidence == unknown
    split = combined("A-c2", "Met", "Partially met", "Not met")
    assert split.by_grader
    confidence = scores_of(interview, silent, split).grading_confidence
    assert confidence == GradingConfidence(claims=1, agreement=1 / 3, no_majority=1)
    # Claude can also grade something that was said as Not answered.
    dodged = combined("A-c1", "Not answered", "Not answered", "Not answered")
    assert scores_of(interview, dodged).grading_confidence.claims == 1


def test_the_gate_does_not_count_a_silence_as_agreement(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask(interview, "A-c1")
    silence(interview)
    interview.finish("user")
    assert grade(Grader()) == 0
    assert main(["gate", str(interview.folder)]) == 0
    scores = FinalScores.model_validate_json((interview.folder / SCORES_FILE).read_bytes())
    assert len(scores.claims) == 1 and scores.grading_confidence.claims == 0
    assert "Grading confidence: not known, " in capsys.readouterr().out


def test_with_no_claim_asked_both_scores_are_0(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask(interview, "A-c1")  # left open
    interview.finish("user")
    assert grade(Grader()) == 0
    scores = run_gate(interview.folder).scores
    assert scores
    assert (scores.mastery, scores.accuracy, scores.weight_reached) == (0, 0, 0)
    assert (scores.claims, scores.left_open, scores.cross_check) == ((), "A-c1", None)
    assert events(settings, "gate.cross_check_diff") == []
    assert events(settings, "gate.no_cross_check") == []
    assert main(["gate", str(interview.folder)]) == 0
    output = capsys.readouterr().out
    assert "only to compare" not in output and "Not checked" not in output


@pytest.mark.parametrize(("given", "mastery"), [("Met", 100), ("Not met", 0)])
def test_with_every_claim_asked_the_accuracy_is_100(
    interview: Interview,  # noqa: F811
    given: Grade,
    mastery: float,
) -> None:
    ids = [claim.id for _, topic in interview.tree.walk() for claim in topic.claims]
    result = scores_of(interview, *(combined(id_, given, given, given) for id_ in ids))
    assert (result.mastery, result.accuracy, result.weight_reached) == (mastery, 100, 100)
    for topic in result.topics:
        assert topic.accuracy and topic.accuracy.certain and topic.accuracy.chance == 1


def test_the_scores_that_claude_stated_are_only_compared(
    interview: Interview,  # noqa: F811
) -> None:
    claim = combined("A-c1", "Met", "Met", "Met")
    alone = scores_of(interview, claim)
    stated = StatedScores(working="", mastery=99, accuracy=alone.accuracy - 0.001)
    result = scores_of(interview, claim, stated=stated)
    check = result.cross_check
    assert check and (check.mastery, check.accuracy) == (stated.mastery, stated.accuracy)
    assert check.mastery_difference == round(99 - alone.mastery, 2)
    assert str(check.accuracy_difference) == "0.0"
    assert result.model_copy(update={"cross_check": None}) == alone


def test_the_command_saves_the_same_scores_each_time(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask(interview, "A-c1", "It caches it.")
    interview.finish("user")
    # One answer for each run, which have a session each.
    different = [graded(name, (2, "caches it")) for name in ("Met", "Partially met", "Not met")]
    assert grade(Grader(*different)) == 0
    capsys.readouterr()

    assert main(["gate", str(interview.folder)]) == 0
    file = interview.folder / SCORES_FILE
    saved = file.read_bytes()
    output = capsys.readouterr().out
    assert main(["gate", str(interview.folder)]) == 0
    assert file.read_bytes() == saved
    assert capsys.readouterr().out == output

    scores = FinalScores.model_validate_json(saved)
    assert scores == run_gate(interview.folder).scores
    (claim,) = scores.claims
    assert sorted(claim.runs) == ["Met", "Not met", "Partially met"]
    assert (claim.grade, claim.needs_review) == ("Partially met", True)
    assert f"No majority for claim A-c1: {', '.join(claim.runs)}\n" in output
    assert "It counts as Partially met, the middle one." in output
    assert f"Mastery Score: {scores.mastery:.2f}\nAccuracy Score: {scores.accuracy:.2f}\n" in output
    assert f"(1 of {len(scores.topics)} topics)\n" in output
    assert scores.grading_confidence == GradingConfidence(claims=1, agreement=1 / 3, no_majority=1)
    assert (
        "Grading confidence: 33.33% agreement between the runs, no majority for 1 of 1 claims\n"
    ) in output
    difference = SCORES["mastery"] - scores.mastery  # type: ignore[operator]
    assert f"  Mastery    5.00, difference {difference:+.2f}\n" in output
    assert "  Accuracy  40.00, difference " in output

    event = events(settings, "gate.scores")[0]
    assert (event["mastery"], event["accuracy"]) == (scores.mastery, scores.accuracy)
    assert (event["claims"], event["needs_review"], event["agreement"]) == (1, 1, 1 / 3)
    check = scores.cross_check
    logged = events(settings, "gate.cross_check_diff")[0]
    assert check
    assert logged["mastery"] == check.mastery_difference
    assert logged["accuracy"] == check.accuracy_difference
    assert "caches it" not in saved.decode()


def _graded(interview: Interview, grade: RunGrader) -> Path:  # noqa: F811
    ask(interview, "A-c1", "It caches it.")
    interview.finish("user")
    assert grade(Grader()) == 0
    return interview.folder


def test_an_interview_with_a_rule_that_the_app_no_longer_has_keeps_its_scores(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    folder = _graded(interview, grade)
    run_gate(folder)
    saved = (folder / SCORES_FILE).read_bytes()
    info: dict[str, Any] = json.loads((folder / INFO_FILE).read_text("utf-8"))
    info["snapshot"]["rule"] = "older"
    (folder / INFO_FILE).write_text(json.dumps(info), "utf-8")
    with pytest.raises(InterviewError, match="cannot score .*rule must be one of"):
        run_gate(folder)
    assert (folder / SCORES_FILE).read_bytes() == saved


@pytest.mark.parametrize("action", ["write", "remove"])
def test_a_file_that_is_in_use_is_explained(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    folder = _graded(interview, grade)

    def in_use(*_: object, **__: object) -> None:
        raise PermissionError(13, "Permission denied")

    if action == "write":
        monkeypatch.setattr(gate, "save", in_use)
    else:
        (folder / INPUTS_FILE).unlink()  # so that there can be no scores
        monkeypatch.setattr(Path, "unlink", in_use)
    # All are in use, so the first one is named: the report is removed before the scores.
    name = "audit_checks.csv" if action == "write" else REPORT_FILE
    with pytest.raises(InterviewError, match=f"cannot {action} .*{name}: Permission"):
        run_gate(folder)
    (event,) = events(settings, "gate.file_failed")
    assert event["action"] == action


def _damage(folder: Path, name: str) -> None:
    (folder / name).write_text("{\n", "utf-8")


def _change_grading(folder: Path, **changes: Any) -> None:
    file = folder / GRADING_FILE
    file.write_text(json.dumps(json.loads(file.read_text("utf-8")) | changes), "utf-8")


@pytest.mark.parametrize(
    "change",
    [
        lambda folder: (folder / INPUTS_FILE).unlink(),
        lambda folder: (folder / GRADING_FILE).unlink(),
        lambda folder: _damage(folder, GRADING_FILE),
        lambda folder: _change_grading(folder, ended=None),
        lambda folder: _change_grading(folder, turns=1),
        lambda folder: _damage(folder, TRANSCRIPT_FILE),
        lambda folder: _damage(folder, POLICY_FILE),
        lambda folder: _damage(folder, TREE_FILE),
    ],
)
def test_scores_from_before_do_not_stay_if_the_files_cannot_be_checked(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[Path], None],
) -> None:
    folder = _graded(interview, grade)
    run_gate(folder)
    change(folder)
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_remove_results", _cannot_remove)
        with pytest.raises(InterviewError, match="\nA result from before is still there: in use"):
            run_gate(folder)
    assert (folder / SCORES_FILE).exists()
    with pytest.raises((InterviewError, TreeError)):
        run_gate(folder)
    assert not (folder / SCORES_FILE).exists()


def test_a_claim_that_was_asked_twice_leaves_no_scores(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask(interview, "A-c1", "It caches it.")
    folder = _graded(interview, grade)
    (folder / SCORES_FILE).write_text("{}", "utf-8")
    assert main(["gate", str(folder)]) == 1
    assert "has problems: 1. So it has no scores" in capsys.readouterr().err
    assert not (folder / SCORES_FILE).exists()


def _cannot_remove(folder: Path) -> None:
    raise InterviewError("in use")


def test_scores_stay_if_it_is_not_known_what_they_were_made_with(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    folder = _graded(interview, grade)
    run_gate(folder)
    _damage(folder, INFO_FILE)
    with pytest.raises(InterviewError, match="does not describe an interview"):
        run_gate(folder)
    assert (folder / SCORES_FILE).exists()


@pytest.mark.parametrize("name", ["mastery", "accuracy"])
@pytest.mark.parametrize("value", [-0.01, 100.01, math.nan, math.inf, -math.inf])
def test_stated_scores_that_are_none_are_refused_by_the_gate(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    name: str,
    value: float,
) -> None:
    folder = _graded(interview, grade)
    _change_grading(folder, stated=SCORES | {name: value})
    with pytest.raises(InterviewError, match=f"stated.{name}: .*must be from 0 to 100"):
        run_gate(folder)
    assert not (folder / SCORES_FILE).exists()


def test_the_gate_says_if_there_is_nothing_to_compare_with(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = _graded(interview, grade)
    _change_grading(folder, stated=None)
    assert main(["gate", str(folder)]) == 0
    output = capsys.readouterr().out
    assert "Mastery Score: 20.00\n" in output
    assert "no scores of Claude to compare with" in output
    assert len(events(settings, "gate.no_cross_check")) == 1
