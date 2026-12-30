"""The final scores of an interview, from the grades that the scoring gate accepted.

The runs of the grader are combined into one grade for each claim (GATE-S5), and the scores are
worked out from those (GATE-S6) and compared with what the grader stated (GATE-S7). ``FinalScores``
is ``scores.json``, with the numbers of every step (GATE-S9).
"""

from collections.abc import Iterable, Sequence
from dataclasses import astuple
from statistics import median_low

from pydantic import AwareDatetime, BaseModel, ConfigDict

from interviewer import __version__
from interviewer.accuracy import PRIORS, SavedSnapshot, TopicAccuracy, accuracy
from interviewer.estimate import UNIFORM_PRIOR
from interviewer.interview_store import Interview
from interviewer.score import (
    GRADE_VALUES,
    Grade,
    TopicScore,
    counted,
    mastery_score,
    reported_mastery,
    reported_reach,
    topic_scores,
)
from interviewer.scoring_inputs import ScoringInput, StatedScores, scoring_snapshot

# From worst to best, for the median.
_ORDER: tuple[Grade, ...] = ("Not answered", "Not met", "Partially met", "Met")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ClaimGrade(_Model):
    """The one grade of a claim that was asked."""

    move: int
    topic_id: str
    claim_id: str
    runs: tuple[Grade, ...]  # what each run gave, in their order
    grade: Grade
    agreement: float  # the share of the runs that gave this grade
    needs_review: bool  # no grade has a majority, so it is the median
    value: float  # what the grade counts, from 0 to 1


class TopicAccuracyStep(_Model):
    """How sure it is that the claims asked stand for the whole topic (ACC-1)."""

    prior: tuple[float, float, float]  # for Not met, Partially met and Met
    raw_chance: float  # before the calibration, from 0 to 1
    chance: float
    certain: bool  # no grades of the open claims could matter, so there is no correction


class TopicResult(_Model):
    topic_id: str
    level: int
    points: float  # its weight; those of all topics add to 100
    pool_size: int  # all its claims
    asked: int
    not_met: int  # with those Not answered
    partially_met: int
    met: int
    sum_of_grades: float
    score: float  # from 0 to 1, and 0 if it was not reached
    earned: float  # points
    accuracy: TopicAccuracyStep | None  # None: not reached


class CrossCheck(_Model):
    """What the grader stated, and how much higher that is than the scores here."""

    mastery: float
    accuracy: float
    mastery_difference: float
    accuracy_difference: float


class Problem(_Model):
    """What a check found wrong. The scores are without the claims that this leaves ungraded."""

    check: str
    line: int | None  # of scoring_inputs.jsonl when it was checked. None: not about one line
    claim_id: str | None  # None also if the line is damaged
    run: int | None
    reason: str


class FinalScores(_Model):
    interview: str  # the name of its folder
    provisional: bool  # there are problems, so the scores can still change (GATE-S8)
    problems: tuple[Problem, ...]
    version: str  # of the app that worked them out
    graded: AwareDatetime | None  # when the grading that they are from was finished. None: not yet
    snapshot: SavedSnapshot
    # As they are shown.
    mastery: float
    accuracy: float
    weight_reached: float  # the points of the topics that were reached
    # Before rounding.
    exact_mastery: float
    exact_accuracy: float
    left_open: str | None  # the claim that was left open, so counts as not asked
    claims: tuple[ClaimGrade, ...]  # in the order asked, without those that have no usable grade
    topics: tuple[TopicResult, ...]  # in the order of the tree
    cross_check: CrossCheck | None  # None: the grader stated no scores


def combine_runs(records: Iterable[ScoringInput]) -> ClaimGrade:
    """``records``: one of each run, all for the same claim."""
    ordered = sorted(records, key=lambda record: record.run)
    runs = tuple(record.grade for record in ordered)
    # A grade that more than half of the runs gave is always the median too.
    grade = _ORDER[median_low(_ORDER.index(given) for given in runs)]
    count = runs.count(grade)
    return ClaimGrade(
        move=ordered[0].move,
        topic_id=ordered[0].topic_id,
        claim_id=ordered[0].claim_id,
        runs=runs,
        grade=grade,
        agreement=count / len(runs),
        needs_review=2 * count <= len(runs),
        value=GRADE_VALUES[counted(grade)],
    )


def final_scores(
    interview: Interview,
    claims: Sequence[ClaimGrade],
    graded: AwareDatetime | None,
    stated: StatedScores | None,
    problems: Sequence[Problem] = (),
) -> FinalScores:
    """``claims``: every one that was asked, or if there are ``problems``, those with a grade.

    Always the same for the same input.
    """
    snapshot = scoring_snapshot(interview.folder, interview.info)
    scores = topic_scores(interview.tree, {claim.claim_id: claim.grade for claim in claims})
    sure = accuracy(scores, snapshot)
    reached = {topic.score.weight.topic.id: topic for topic in sure.topics}
    mastery = reported_mastery(scores)
    return FinalScores(
        interview=interview.folder.name,
        provisional=bool(problems),
        problems=tuple(problems),
        version=__version__,
        graded=graded,
        snapshot=interview.info.snapshot,
        mastery=mastery,
        accuracy=sure.reported(),
        weight_reached=reported_reach(scores),
        exact_mastery=mastery_score(scores),
        exact_accuracy=sure.score,
        left_open=interview.left_open,
        claims=tuple(claims),
        topics=tuple(
            _topic_result(score, reached.get(score.weight.topic.id), snapshot.priors)
            for score in scores
        ),
        cross_check=_cross_check(stated, mastery, sure.reported()) if stated else None,
    )


def _topic_result(score: TopicScore, sure: TopicAccuracy | None, priors: str) -> TopicResult:
    not_met, partially_met, met = score.counts
    step = None
    if sure:
        step = TopicAccuracyStep(
            prior=astuple(PRIORS[priors].get(score.weight.level, UNIFORM_PRIOR)),
            raw_chance=sure.raw_chance,
            chance=sure.chance,
            certain=sure.certain,
        )
    return TopicResult(
        topic_id=score.weight.topic.id,
        level=score.weight.level,
        points=score.weight.points,
        pool_size=len(score.weight.topic.claims),
        asked=score.asked,
        not_met=not_met,
        partially_met=partially_met,
        met=met,
        sum_of_grades=GRADE_VALUES["Partially met"] * partially_met + GRADE_VALUES["Met"] * met,
        score=score.score,
        earned=score.earned,
        accuracy=step,
    )


def _cross_check(stated: StatedScores, mastery: float, accuracy: float) -> CrossCheck:
    return CrossCheck(
        mastery=stated.mastery,
        accuracy=stated.accuracy,
        mastery_difference=_difference(stated.mastery, mastery),
        accuracy_difference=_difference(stated.accuracy, accuracy),
    )


def _difference(stated: float, worked_out: float) -> float:
    return round(stated - worked_out, 2) + 0.0  # never -0.0
