"""The final scores of an interview, from the grades that the scoring gate accepted.

The runs of the grader are combined into one grade for each claim (GATE-S5), and the scores are
worked out from those (GATE-S6) and compared with what the grader stated (GATE-S7). ``FinalScores``
is ``scores.json``, with the numbers of every step (GATE-S9). It also flags what makes an interview
less reliable, which changes no score: claims that the interviewer gave away (GRADE-6) and a pattern
of claims that were not answered (GRADE-8). How far the runs agreed is reported beside the scores,
because the Accuracy Score takes the grades as right (ACC-4).
"""

import math
import platform
from collections.abc import Iterable, Sequence
from dataclasses import astuple, dataclass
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
from interviewer.scoring_inputs import Leak, ScoringInput, StatedScores, scoring_snapshot

# From worst to best, for the median.
_ORDER: tuple[Grade, ...] = ("Not answered", "Not met", "Partially met", "Met")

# From how many claims that were not answered on it is a pattern, and from what share of all that
# were asked. A few can happen to anyone, such as by a question that was not clear.
EVASION_CLAIMS = 3
EVASION_SHARE = 0.25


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
    by_grader: bool  # False: the person said nothing, so the app wrote Not answered for each run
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


class LeakFlag(_Model):
    """The interviewer gave this claim away before it was over. grading.json has the words."""

    claim_id: str
    turn: int


class Evasion(_Model):
    """How many claims were not answered."""

    flagged: bool  # they are a pattern
    not_answered: tuple[str, ...]  # their claims
    share: float  # of the claims that were asked, from 0 to 1


class GradingConfidence(_Model):
    """How far the runs of the grader agreed (ACC-4). The Accuracy Score has no part in it.

    Only of the claims that the grader graded more than once: the app's own grades always agree.
    """

    claims: int
    agreement: float | None  # the average of theirs, from 0 to 1. None: there are no such claims
    no_majority: float | None  # the share of them that has no majority, from 0 to 1


@dataclass(frozen=True)
class Check:
    """How many passed a check of the scoring gate, and how many did not."""

    name: str
    passed: int
    failed: int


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
    # The Python and the computer that they were worked out with, because the last digit of a sum
    # can depend on them. None: from before this was saved.
    runtime: str | None = None
    graded: AwareDatetime | None  # when the grading that they are from was finished. None: not yet
    snapshot: SavedSnapshot
    # As they are shown.
    mastery: float
    accuracy: float
    weight_reached: float  # the points of the topics that were reached
    grading_confidence: GradingConfidence
    # Before rounding.
    exact_mastery: float
    exact_accuracy: float
    left_open: str | None  # the claim that was left open, so counts as not asked
    claims: tuple[ClaimGrade, ...]  # in the order asked, without those that have no usable grade
    topics: tuple[TopicResult, ...]  # in the order of the tree
    cross_check: CrossCheck | None  # None: the grader stated no scores
    leaks: tuple[LeakFlag, ...] | None  # None: not checked, or not usable
    evasion: Evasion


def current_runtime() -> str:
    """Such as "CPython 3.12.3 64bit, Windows AMD64"."""
    python = f"{platform.python_implementation()} {platform.python_version()}"
    return f"{python} {platform.architecture()[0]}, {platform.system()} {platform.machine()}"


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
        by_grader=bool(ordered[0].answer_turns),  # the gate checks that all runs have the same
        value=GRADE_VALUES[counted(grade)],
    )


def final_scores(
    interview: Interview,
    claims: Sequence[ClaimGrade],
    graded: AwareDatetime | None,
    stated: StatedScores | None,
    problems: Sequence[Problem] = (),
    leaks: Iterable[Leak] | None = None,
) -> FinalScores:
    """``claims``: every one that was asked, or if there are ``problems``, those with a grade.

    Always the same for the same input and ``current_runtime``.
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
        runtime=current_runtime(),
        graded=graded,
        snapshot=interview.info.snapshot,
        mastery=mastery,
        accuracy=sure.reported(),
        weight_reached=reported_reach(scores),
        grading_confidence=grading_confidence(claims),
        exact_mastery=mastery_score(scores),
        exact_accuracy=sure.score,
        left_open=interview.left_open,
        claims=tuple(claims),
        topics=tuple(
            _topic_result(score, reached.get(score.weight.topic.id), snapshot.priors)
            for score in scores
        ),
        cross_check=_cross_check(stated, mastery, sure.reported()) if stated else None,
        leaks=None if leaks is None else _leak_flags(leaks),
        evasion=evasion(claims),
    )


def _leak_flags(leaks: Iterable[Leak]) -> tuple[LeakFlag, ...]:
    """Each claim and turn once, in the order said."""
    found = {(leak.turn, leak.claim_id) for leak in leaks}
    return tuple(LeakFlag(claim_id=claim_id, turn=turn) for turn, claim_id in sorted(found))


def evasion(claims: Sequence[ClaimGrade]) -> Evasion:
    """By the grade that counts. "I don't know" is an answer, graded Not met (GRADE-3)."""
    skipped = tuple(claim.claim_id for claim in claims if claim.grade == "Not answered")
    share = len(skipped) / len(claims) if claims else 0.0
    return Evasion(
        flagged=len(skipped) >= EVASION_CLAIMS and share >= EVASION_SHARE,
        not_answered=skipped,
        share=share,
    )


def grading_confidence(claims: Iterable[ClaimGrade]) -> GradingConfidence:
    graded = [claim for claim in claims if claim.by_grader and len(claim.runs) > 1]
    if not graded:
        return GradingConfidence(claims=0, agreement=None, no_majority=None)
    return GradingConfidence(
        claims=len(graded),
        agreement=math.fsum(claim.agreement for claim in graded) / len(graded),
        no_majority=sum(claim.needs_review for claim in graded) / len(graded),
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
