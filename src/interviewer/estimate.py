"""What each reached topic would score if its whole pool of claims were asked (SCORE-6, SCORE-7).

This only feeds the Accuracy Score. The Mastery Score stays the average of the claims asked.
"""

import logging
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import astuple, dataclass

from interviewer.logs import log_event
from interviewer.score import TopicScore
from interviewer.tree import CLAIMS, Topic, TreeError

# Far above any useful prior. With at most MAX_POOL claims the calculation cannot overflow.
MAX_PRIOR = 1_000_000
MAX_POOL = CLAIMS[1]


@dataclass(frozen=True)
class GradePrior:
    """What is expected of a topic's grades before any answer: a Dirichlet distribution.

    Each number acts like that many earlier answers with that grade. All 1 is the uniform prior.
    """

    not_met: float = 1
    partially_met: float = 1
    met: float = 1

    def __post_init__(self) -> None:
        for value in astuple(self):
            if not 0 < value <= MAX_PRIOR:  # also refuses nan
                raise ValueError(f"a prior must be above 0 and at most {MAX_PRIOR}, not {value}")


UNIFORM_PRIOR = GradePrior()


@dataclass(frozen=True)
class TopicEstimate:
    score: TopicScore
    # The chance of each score the whole pool could have. Place h is for h half points in all
    # (Partially met is 1, Met is 2), so for a pool of n claims it is the score h / (2 * n).
    pool_chances: tuple[float, ...]


def estimate_topics(
    scores: Sequence[TopicScore], priors: Mapping[int, GradePrior] | None = None
) -> list[TopicEstimate]:
    """The estimate of each reached topic, from its own answers only.

    ``priors`` holds the prior of each level of the tree. A level it leaves out has the uniform one.
    A topic with more than ``MAX_POOL`` claims raises ``TreeError``, reached or not, so that a tree
    that cannot be used is refused at the first update. Its other shape rules are not checked.
    """
    start = time.perf_counter()
    for score in scores:
        check_pool(score.weight.topic)
    estimates = []
    for score in scores:
        if score.reached:
            prior = (priors or {}).get(score.weight.level, UNIFORM_PRIOR)
            pool_size = len(score.weight.topic.claims)
            chances = pool_chances(score.counts, prior, pool_size)
            estimates.append(TopicEstimate(score, chances))
    seconds = round(time.perf_counter() - start, 3)
    log_event(logging.INFO, "estimate.update", topics=len(estimates), seconds=seconds)
    return estimates


def check_pool(topic: Topic) -> None:
    if len(topic.claims) > MAX_POOL:
        raise TreeError(
            f"topic {topic.id} has {len(topic.claims)} claims, "
            f"and the most that can be estimated is {MAX_POOL}"
        )


def pool_chances(
    counts: tuple[int, int, int], prior: GradePrior, pool_size: int
) -> tuple[float, ...]:
    """Exact: adds up every way the claims without a grade could still be graded.

    A Not answered claim is one of them: it says nothing about the topic.
    """
    unasked = pool_size - sum(counts)
    not_met, partially_met, met = (
        _ways(value + count, unasked) for value, count in zip(astuple(prior), counts, strict=True)
    )
    earned = counts[1] + 2 * counts[2]
    chances = [0.0] * (2 * pool_size + 1)
    for p in range(unasked + 1):
        for m in range(unasked - p + 1):
            chances[earned + p + 2 * m] += not_met[unasked - p - m] * partially_met[p] * met[m]
    total = math.fsum(chances)
    return tuple(chance / total for chance in chances)


def _ways(alpha: float, most: int) -> list[float]:
    """One grade's factor in the Dirichlet multinomial, for 0 to ``most`` claims with that grade.

    For n claims it is alpha (alpha + 1) ... (alpha + n - 1) / n!.
    """
    ways = [1.0]
    for n in range(1, most + 1):
        ways.append(ways[-1] * (alpha + (n - 1)) / n)  # in this order, a tiny alpha is kept
    return ways
