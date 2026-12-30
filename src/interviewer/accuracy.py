"""The Accuracy Score: how sure it is that the claims asked stand for the whole pools (ACC-1)."""

import math
from collections.abc import Iterable, Sequence
from copy import copy
from dataclasses import astuple, dataclass
from functools import cache
from typing import Self

from pydantic import BaseModel, ConfigDict

from interviewer.calibration import NOT_CALIBRATED, Calibration, corrected, load_calibrations
from interviewer.estimate import (
    UNIFORM_PRIOR,
    TopicEstimate,
    estimate_topics,
    pool_chances,
)
from interviewer.priors import LevelPriors, load_versions
from interviewer.score import SCORING_RULE, Grade, TopicScore, counted, reported_points
from interviewer.tree import TopicTree, topic_weights

METHOD = "dirichlet-multinomial"

# The grades that count, in the order that every triple of counts has them.
GRADE_ORDER: tuple[Grade, ...] = ("Not met", "Partially met", "Met")

# A version is never changed once used, so that an old score can be worked out again.
PRIORS: dict[str, LevelPriors] = load_versions()
LATEST_PRIORS = list(PRIORS)[-1]

CALIBRATIONS: dict[str, Calibration] = load_calibrations()


@dataclass(frozen=True)
class ScoringSnapshot:
    """Everything besides the tree and the grades that the scores depend on."""

    rule: str = SCORING_RULE
    method: str = METHOD
    priors: str = LATEST_PRIORS
    calibration: str = NOT_CALIBRATED
    delta: float = 10  # points, on a topic's scale of 0 to 100

    def __post_init__(self) -> None:
        known = {
            "rule": (SCORING_RULE,),
            "method": (METHOD,),
            "priors": tuple(PRIORS),
            "calibration": (NOT_CALIBRATED, *CALIBRATIONS),
        }
        for name, values in known.items():
            value = getattr(self, name)
            if value not in values:
                raise ValueError(f"{name} must be one of {', '.join(values)}, not {value!r}")
        if not 0 < self.delta <= 100:  # also refuses nan
            raise ValueError(f"delta must be above 0 and at most 100, not {self.delta}")
        if self.calibration != NOT_CALIBRATED:
            fitted = CALIBRATIONS[self.calibration]
            if not _fits(fitted, self):
                raise ValueError(
                    f"calibration {self.calibration} is only for scoring rule {fitted.rule}, "
                    f"method {fitted.method}, priors {fitted.priors} and delta {fitted.delta:g}"
                )


class SavedSnapshot(BaseModel):
    """A snapshot as a file holds it, also one that this version of the app no longer knows.

    All of them are required, because ``ScoringSnapshot`` fills in what is missing.
    """

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    rule: str
    method: str
    priors: str
    calibration: str
    delta: float


def _fits(calibration: Calibration, snapshot: ScoringSnapshot) -> bool:
    """Whether it was fitted on chances worked out with the same settings."""
    return (calibration.rule, calibration.method, calibration.priors, calibration.delta) == (
        snapshot.rule,
        snapshot.method,
        snapshot.priors,
        snapshot.delta,
    )


def latest_calibration(priors: str, delta: float = ScoringSnapshot.delta) -> str:
    """The latest one for these, with the default of all else, or none if there is none."""
    wanted = ScoringSnapshot(priors=priors, delta=delta)
    fitting = [name for name, version in CALIBRATIONS.items() if _fits(version, wanted)]
    return fitting[-1] if fitting else NOT_CALIBRATED


@dataclass(frozen=True)
class TopicAccuracy:
    score: TopicScore
    # P_t: the chance that the whole pool scores within delta points of the claims asked,
    # corrected by the calibration if there is one.
    chance: float
    raw_chance: float  # before that correction
    # Whether no grades of the open claims could move it further. The chance alone can't tell:
    # one just below 1 can be stored as 1.
    certain: bool

    def reported(self, decimals: int = 2) -> float:
        """The chance in percent, as it is shown."""
        return reported_chance(100 * self.chance, self.certain, decimals)


@dataclass(frozen=True)
class Accuracy:
    snapshot: ScoringSnapshot
    topics: tuple[TopicAccuracy, ...]  # the reached ones, in the order of ``walk``

    @property
    def score(self) -> float:
        """From 0 to 100, not rounded: the average P_t by topic weight, 0 with no answers."""
        return average_chance((topic.score.weight.points, topic.chance) for topic in self.topics)

    def reported(self, decimals: int = 2) -> float:
        """As it is shown."""
        return reported_chance(self.score, all(topic.certain for topic in self.topics), decimals)


def average_chance(topics: Iterable[tuple[float, float]]) -> float:
    """The Accuracy Score of the reached topics, each given as its points and its P_t."""
    pairs = list(topics)
    total = math.fsum(points for points, _ in pairs)
    if total == 0:
        return 0
    earned = math.fsum(points * chance for points, chance in pairs)
    return 100 * (earned / total)  # in this order, full certainty is exactly 100


def reported_chance(percent: float, certain: bool, decimals: int = 2) -> float:
    """Rounded, but 100 is only for certainty and 0 only for a true 0 (ACC-1)."""
    rounded = reported_points(percent, certain, decimals)
    return 10**-decimals if rounded == 0 and percent > 0 else rounded


def snapshot_with(delta: float) -> ScoringSnapshot:
    """The default for this delta. A calibration is only right for the delta it was fitted with."""
    return ScoringSnapshot(calibration=latest_calibration(LATEST_PRIORS, delta), delta=delta)


DEFAULT_SNAPSHOT = snapshot_with(ScoringSnapshot.delta)


def accuracy(
    scores: Sequence[TopicScore], snapshot: ScoringSnapshot = DEFAULT_SNAPSHOT
) -> Accuracy:
    """The Accuracy Score of the result of ``topic_scores``. Exact: no random draws.

    A topic with too many claims to estimate raises ``TreeError``.
    """
    estimates = estimate_topics(scores, PRIORS[snapshot.priors])
    topics = tuple(_topic_accuracy(e, snapshot) for e in estimates)
    return Accuracy(snapshot, topics)


def _topic_accuracy(estimate: TopicEstimate, snapshot: ScoringSnapshot) -> TopicAccuracy:
    chance, certain = _chance(estimate.score.counts, estimate.pool_chances, snapshot.delta)
    return TopicAccuracy(estimate.score, _calibrated(chance, certain, snapshot), chance, certain)


def _calibrated(chance: float, certain: bool, snapshot: ScoringSnapshot) -> float:
    """Certainty needs no correction: it does not depend on what the priors expect."""
    if certain or snapshot.calibration == NOT_CALIBRATED:
        return chance
    return corrected(chance, CALIBRATIONS[snapshot.calibration].steps)


@cache
def sample_chance(
    counts: tuple[int, int, int], pool_size: int, level: int, snapshot: ScoringSnapshot
) -> float:
    """P_t of a topic with these grade counts, 0 with none. For a policy: fast and not logged.

    Without the calibration, to compare topics by what another answer adds: corrected chances stay
    the same over a whole step, which hides it.
    """
    return _sample_chance(counts, pool_size, level, snapshot)[0]


@cache
def calibrated_sample_chance(
    counts: tuple[int, int, int], pool_size: int, level: int, snapshot: ScoringSnapshot
) -> float:
    """The same with the calibration, as the Accuracy Score has it."""
    return _calibrated(*_sample_chance(counts, pool_size, level, snapshot), snapshot)


def _sample_chance(
    counts: tuple[int, int, int], pool_size: int, level: int, snapshot: ScoringSnapshot
) -> tuple[float, bool]:
    if sum(counts) == 0:
        return 0, True
    prior = PRIORS[snapshot.priors].get(level, UNIFORM_PRIOR)
    return _chance(counts, pool_chances(counts, prior, pool_size), snapshot.delta)


@cache
def next_sample_chance(
    counts: tuple[int, int, int], pool_size: int, level: int, snapshot: ScoringSnapshot
) -> float:
    """What ``sample_chance`` is expected to be after one more answer, over the possible grades."""
    not_met, partially_met, met = counts
    after = (
        (not_met + 1, partially_met, met),
        (not_met, partially_met + 1, met),
        (not_met, partially_met, met + 1),
    )
    prior = PRIORS[snapshot.priors].get(level, UNIFORM_PRIOR)
    likely = [value + count for value, count in zip(astuple(prior), counts, strict=True)]
    chances = [sample_chance(grades, pool_size, level, snapshot) for grades in after]
    return math.sumprod(likely, chances) / math.fsum(likely)


class RunningAccuracy:
    """The Accuracy Score after each answer. ``accuracy`` gives the same, but far more slowly."""

    def __init__(self, tree: TopicTree, snapshot: ScoringSnapshot = DEFAULT_SNAPSHOT) -> None:
        self.snapshot = snapshot
        self.answers = 0
        self.wrong = 0  # those of them that count as Not met
        self.unanswered = 0  # those of the wrong ones graded Not answered
        self._weights = {weight.topic.id: weight for weight in topic_weights(tree)}
        self._counts: dict[str, tuple[int, int, int]] = {}
        self._topics: dict[str, tuple[float, float]] = {}  # the points and P_t of those reached

    def copy(self) -> Self:
        """One that can go on by itself."""
        other = copy(self)
        other._counts = dict(self._counts)
        other._topics = dict(self._topics)
        return other

    def add(self, topic_id: str, grade: Grade) -> None:
        self.answers += 1
        self.wrong += counted(grade) == "Not met"
        self.unanswered += grade == "Not answered"
        not_met, partially_met, met = (
            count + (counted(grade) == name)
            for name, count in zip(GRADE_ORDER, self.counts(topic_id), strict=True)
        )
        counts = self._counts[topic_id] = (not_met, partially_met, met)
        weight = self._weights[topic_id]
        size = len(weight.topic.claims)
        chance = calibrated_sample_chance(counts, size, weight.level, self.snapshot)
        self._topics[topic_id] = (weight.points, chance)

    def counts(self, topic_id: str) -> tuple[int, int, int]:
        return self._counts.get(topic_id, (0, 0, 0))

    def level(self, topic_id: str) -> int:
        return self._weights[topic_id].level

    @property
    def score(self) -> float:
        return average_chance(self._topics.values())


def within_delta(
    counts: tuple[int, int, int], half_points: int, pool_size: int, delta: float
) -> bool:
    """Whether a pool that earns these half points scores within delta of the claims asked.

    Compares whole numbers, so that a pool score exactly delta points away always counts.
    """
    _, partially_met, met = counts
    asked = sum(counts)
    gap = abs(half_points * asked - (partially_met + 2 * met) * pool_size)
    return 100 * gap <= delta * 2 * asked * pool_size


def is_certain(counts: tuple[int, int, int], pool_size: int, delta: float) -> bool:
    """Whether the whole pool scores within delta, whatever the grades of its open claims."""
    _, partially_met, met = counts
    lowest = partially_met + 2 * met
    highest = lowest + 2 * (pool_size - sum(counts))
    return all(within_delta(counts, end, pool_size, delta) for end in (lowest, highest))


def _chance(
    counts: tuple[int, int, int], pool: Sequence[float], delta: float
) -> tuple[float, bool]:
    """The chance, and whether it is certain."""
    pool_size = len(pool) // 2
    if is_certain(counts, pool_size, delta):
        return 1, True
    # The places of pool are half points.
    chance = math.fsum(c for h, c in enumerate(pool) if within_delta(counts, h, pool_size, delta))
    return min(chance, 1), False
