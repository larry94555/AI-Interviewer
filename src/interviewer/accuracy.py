"""The Accuracy Score: how sure it is that the claims asked stand for the whole pools (ACC-1)."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from interviewer.estimate import GradePrior, TopicEstimate, estimate_topics
from interviewer.score import TopicScore, reported_points

METHOD = "dirichlet-multinomial"

# Each version of the priors: the prior of each level. A level it leaves out has the uniform one.
# A version is never changed once used, so that an old score can be worked out again.
PRIORS: dict[str, Mapping[int, GradePrior]] = {"uniform": {}}

CALIBRATIONS = ("none",)


@dataclass(frozen=True)
class ScoringSnapshot:
    """Everything besides the tree and the grades that the Accuracy Score depends on."""

    method: str = METHOD
    priors: str = "uniform"
    calibration: str = "none"
    delta: float = 10  # points, on a topic's scale of 0 to 100

    def __post_init__(self) -> None:
        known = {"method": (METHOD,), "priors": tuple(PRIORS), "calibration": CALIBRATIONS}
        for name, values in known.items():
            value = getattr(self, name)
            if value not in values:
                raise ValueError(f"{name} must be one of {', '.join(values)}, not {value!r}")
        if not 0 < self.delta <= 100:  # also refuses nan
            raise ValueError(f"delta must be above 0 and at most 100, not {self.delta}")


@dataclass(frozen=True)
class TopicAccuracy:
    score: TopicScore
    # P_t: the chance that the whole pool scores within delta points of the claims asked.
    chance: float


@dataclass(frozen=True)
class Accuracy:
    snapshot: ScoringSnapshot
    topics: tuple[TopicAccuracy, ...]  # the reached ones, in the order of ``walk``

    @property
    def score(self) -> float:
        """From 0 to 100, not rounded: the average P_t by topic weight, 0 with no answers."""
        total = math.fsum(topic.score.weight.points for topic in self.topics)
        if total == 0:
            return 0
        return 100 * math.fsum(t.score.weight.points * t.chance for t in self.topics) / total

    def reported(self, decimals: int = 2) -> float:
        """As it is shown. Only when every P_t is 1 is it 100."""
        certain = all(topic.chance == 1 for topic in self.topics)
        return reported_points(self.score, certain, decimals)


DEFAULT_SNAPSHOT = ScoringSnapshot()


def accuracy(
    scores: Sequence[TopicScore], snapshot: ScoringSnapshot = DEFAULT_SNAPSHOT
) -> Accuracy:
    """The Accuracy Score of the result of ``topic_scores``. Exact: no random draws.

    A topic with too many claims to estimate raises ``TreeError``.
    """
    estimates = estimate_topics(scores, PRIORS[snapshot.priors])
    topics = tuple(TopicAccuracy(e.score, _chance_within(e, snapshot.delta)) for e in estimates)
    return Accuracy(snapshot, topics)


def _chance_within(estimate: TopicEstimate, delta: float) -> float:
    """Compares whole numbers, so that a pool score exactly delta points away always counts."""
    _, partially_met, met = estimate.score.counts
    earned = partially_met + 2 * met  # in half points, like the places of pool_chances
    asked = estimate.score.asked
    pool_size = len(estimate.score.weight.topic.claims)
    within = [
        chance
        for half_points, chance in enumerate(estimate.pool_chances)
        if 100 * abs(half_points * asked - earned * pool_size) <= delta * 2 * asked * pool_size
    ]
    # Divided, so that it is exactly 1 when no other score is possible.
    return math.fsum(within) / math.fsum(estimate.pool_chances)
