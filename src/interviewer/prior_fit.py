"""Fitting new priors for the Accuracy Score on the results of the harness (SCORE-10).

A prior is fitted by empirical Bayes: it is the one that makes the grades of many earlier
interviews most likely. Only the grades asked are used, because a real interview has no others.
"""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import astuple, dataclass
from pathlib import Path

from interviewer.estimate import GradePrior
from interviewer.harness_results import Counts, FitError, Source, read_training
from interviewer.priors import LevelPriors

# A level with fewer topics than this keeps the uniform prior: too few to fit three numbers on.
# Only topics with 2 answers or more count, because one answer says nothing about how alike the
# grades within a topic are, and so nothing about how sure a prior may be.
MIN_TOPICS = 100

# A grade that no topic got would be fitted as impossible, which it is not.
MIN_PRIOR = 0.01

DECIMALS = 4
MAX_STEPS = 20_000


class CannotFit(Exception):
    """These topics do not settle a prior. The message is the reason, for the user."""


@dataclass(frozen=True)
class Fit:
    """New priors and what they were fitted on. Saved as it is, in JSON."""

    levels: LevelPriors
    not_fitted: Mapping[int, str]  # the levels that keep the uniform prior, and why
    topics: Mapping[int, int]  # how many each level had, fitted or not
    interviews: int
    policies: Sequence[str]
    profiles: Sequence[str]
    source: Source
    results_sha256: str


def fit_prior(topics: Sequence[Counts]) -> GradePrior:
    """The most likely prior for topics with these grade counts, by Minka's fixed point steps.

    Raises ``CannotFit`` if they do not settle one, never a prior that only looks fitted.
    """
    if sum(sum(counts) >= 2 for counts in topics) < MIN_TOPICS:
        raise CannotFit(f"fewer than {MIN_TOPICS} topics with 2 answers or more")
    # How many topics have more than n answers with each grade, and more than n answers in all.
    more = [_more_than([counts[grade] for counts in topics]) for grade in range(3)]
    more_in_all = _more_than([sum(counts) for counts in topics])
    prior = [1.0, 1.0, 1.0]
    for _ in range(MAX_STEPS):
        expected = _pull(more_in_all, math.fsum(prior))
        new = [
            max(MIN_PRIOR, value * _pull(more[grade], value) / expected)
            for grade, value in enumerate(prior)
        ]
        done = all(math.isclose(a, b, rel_tol=1e-9) for a, b in zip(new, prior, strict=True))
        prior = new
        if done:
            break
    else:  # as when all topics are alike: then the more sure the prior, the better it fits
        raise CannotFit("the numbers did not settle")
    if any(value == MIN_PRIOR and more[grade] for grade, value in enumerate(prior)):
        raise CannotFit("the numbers of grades that were given went to 0")
    return GradePrior(*(round(value, DECIMALS) for value in prior))


def _more_than(numbers: Sequence[int]) -> list[int]:
    return [sum(number > n for number in numbers) for n in range(max(numbers))]


def _pull(more: Sequence[int], value: float) -> float:
    return math.fsum(count / (value + n) for n, count in enumerate(more))


def fit_results(results_file: Path) -> Fit:
    """Fit each level on the training interviews in the results of ``harness run``."""
    training = read_training(results_file)
    topics: dict[int, list[Counts]] = defaultdict(list)
    for row in training.interviews:
        for topic in row.topics:
            topics[topic.level].append(topic.counts)
    levels: dict[int, GradePrior] = {}
    not_fitted: dict[int, str] = {}
    for level, counts in sorted(topics.items()):
        try:
            levels[level] = fit_prior(counts)
        except CannotFit as reason:
            not_fitted[level] = str(reason)
    if not levels:
        reasons = "".join(f"; level {level}: {reason}" for level, reason in not_fitted.items())
        raise FitError(f"no level of {results_file} can be fitted{reasons}")
    return Fit(
        levels=levels,
        not_fitted=not_fitted,
        topics={level: len(counts) for level, counts in sorted(topics.items())},
        interviews=len(training.interviews),
        policies=training.policies,
        profiles=training.profiles,
        source=training.source,
        results_sha256=training.results_sha256,
    )


def shown(prior: GradePrior) -> str:
    return " / ".join(f"{value:g}" for value in astuple(prior))
