"""The Accuracy Score: how sure it is that the claims asked stand for the whole pools (ACC-1)."""

import math
from collections.abc import Iterable, Sequence
from dataclasses import astuple, dataclass
from functools import cache

from interviewer.calibration import NOT_CALIBRATED, Calibration, corrected, load_calibrations
from interviewer.estimate import (
    UNIFORM_PRIOR,
    TopicEstimate,
    estimate_topics,
    pool_chances,
)
from interviewer.priors import LevelPriors, load_versions
from interviewer.score import TopicScore, reported_points

METHOD = "dirichlet-multinomial"

# A version is never changed once used, so that an old score can be worked out again.
PRIORS: dict[str, LevelPriors] = load_versions()
LATEST_PRIORS = list(PRIORS)[-1]

CALIBRATIONS: dict[str, Calibration] = load_calibrations()


@dataclass(frozen=True)
class ScoringSnapshot:
    """Everything besides the tree and the grades that the Accuracy Score depends on."""

    method: str = METHOD
    priors: str = LATEST_PRIORS
    calibration: str = NOT_CALIBRATED
    delta: float = 10  # points, on a topic's scale of 0 to 100

    def __post_init__(self) -> None:
        known = {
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
            if (self.method, self.priors, self.delta) != (
                fitted.method,
                fitted.priors,
                fitted.delta,
            ):
                raise ValueError(
                    f"calibration {self.calibration} is only for method {fitted.method}, "
                    f"priors {fitted.priors} and delta {fitted.delta:g}"
                )


def latest_calibration(priors: str) -> str:
    """The latest one for these priors, with the default of all else, or none if there is none."""
    default = ScoringSnapshot(priors=priors)
    settings = (default.method, default.priors, default.delta)
    fitting = [n for n, c in CALIBRATIONS.items() if (c.method, c.priors, c.delta) == settings]
    return fitting[-1] if fitting else NOT_CALIBRATED


@dataclass(frozen=True)
class TopicAccuracy:
    score: TopicScore
    # P_t: the chance that the whole pool scores within delta points of the claims asked,
    # corrected by the calibration if there is one.
    chance: float
    # Whether no grades of the open claims could move it further. The chance alone can't tell:
    # one just below 1 can be stored as 1.
    certain: bool

    def reported(self, decimals: int = 2) -> float:
        """The chance in percent, as it is shown."""
        return _reported(100 * self.chance, self.certain, decimals)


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
        return _reported(self.score, all(topic.certain for topic in self.topics), decimals)


def average_chance(topics: Iterable[tuple[float, float]]) -> float:
    """The Accuracy Score of the reached topics, each given as its points and its P_t."""
    pairs = list(topics)
    total = math.fsum(points for points, _ in pairs)
    if total == 0:
        return 0
    earned = math.fsum(points * chance for points, chance in pairs)
    return 100 * (earned / total)  # in this order, full certainty is exactly 100


def _reported(percent: float, certain: bool, decimals: int) -> float:
    """Rounded, but 100 is only for certainty and 0 only for a true 0 (ACC-1)."""
    rounded = reported_points(percent, certain, decimals)
    return 10**-decimals if rounded == 0 and percent > 0 else rounded


DEFAULT_SNAPSHOT = ScoringSnapshot(calibration=latest_calibration(LATEST_PRIORS))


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
    return TopicAccuracy(estimate.score, _calibrated(chance, certain, snapshot), certain)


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
