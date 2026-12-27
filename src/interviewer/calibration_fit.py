"""Fitting a new calibration for the Accuracy Score on the results of the harness (ACC-5).

It is an isotonic regression: of all corrections that never turn a higher chance into a lower one,
the one closest to how often each chance was right.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from interviewer.accuracy import sample_chance, within_delta
from interviewer.calibration import Step
from interviewer.harness_results import FitError, Source, read_training
from interviewer.policy import INTERVIEW_POLICY

# Only the interviews of the policy that real interviews use count. How often a chance is right
# depends on when a policy leaves a topic, so one calibration cannot fit them all.
POLICY = INTERVIEW_POLICY

# Chances next to each other are taken together until they have this many topics, because the share
# that was right says little about fewer.
MIN_STEP_TOPICS = 100

# With fewer topics than this, the steps are too few or too rough to correct anything.
MIN_TOPICS = 1000


@dataclass(frozen=True)
class CalibrationFit:
    """A new calibration and what it was fitted on. Saved as it is, in JSON."""

    steps: Sequence[Step]
    topics: int
    interviews: int
    policy: str
    profiles: Sequence[str]
    source: Source
    results_sha256: str


@dataclass
class _Group:
    """Topics with chances next to each other."""

    first: float
    last: float
    topics: int
    right: int

    @property
    def share(self) -> float:
        """As if one more was right and one more wrong, so that it is never 0 or 1.

        No number of simulated topics makes a chance certain.
        """
        return (self.right + 1) / (self.topics + 2)

    def take(self, other: "_Group") -> None:
        """Add the next group."""
        self.last = other.last
        self.topics += other.topics
        self.right += other.right


def fit_steps(chances: Iterable[tuple[float, bool]]) -> list[Step]:
    """The calibration for topics given as the chance worked out and whether it was right."""
    groups: list[_Group] = []
    for group in _large_groups(chances):
        groups.append(group)
        while len(groups) > 1 and groups[-2].share >= groups[-1].share:
            last = groups.pop()
            groups[-1].take(last)
    # A step starts halfway between two chances, so that the last digits never move one across.
    # Nothing is rounded: that could skip a step, or make a chance 0 or 1.
    starts = [0.0]
    starts += [(low.last + high.first) / 2 for low, high in zip(groups, groups[1:], strict=False)]
    return [Step(start, group.share) for start, group in zip(starts, groups, strict=True)]


def _large_groups(chances: Iterable[tuple[float, bool]]) -> list[_Group]:
    groups: list[_Group] = []
    # The same chance can differ in its last digits when it is worked out from other grades.
    rounded = sorted((round(chance, 9), right) for chance, right in chances)
    for chance, same in groupby(rounded, key=lambda pair: pair[0]):
        outcomes = [right for _, right in same]
        group = _Group(chance, chance, len(outcomes), sum(outcomes))
        if groups and groups[-1].topics < MIN_STEP_TOPICS:
            groups[-1].take(group)
        else:
            groups.append(group)
    if len(groups) > 1 and groups[-1].topics < MIN_STEP_TOPICS:
        last = groups.pop()
        groups[-1].take(last)
    return groups


def fit_calibration(results_file: Path) -> CalibrationFit:
    """Fit on the training interviews in the results of ``harness run``."""
    training = read_training(results_file)
    snapshot = training.source.snapshot
    interviews = [row for row in training.interviews if row.policy == POLICY]
    chances = []
    for topic in (topic for row in interviews for topic in row.topics):
        if topic.certain:  # right by definition, and never corrected
            continue
        _, partially_met, met = topic.pool_counts
        size = sum(topic.pool_counts)
        chances.append(
            (
                sample_chance(topic.counts, size, topic.level, snapshot),
                within_delta(topic.counts, partially_met + 2 * met, size, snapshot.delta),
            )
        )
    if len(chances) < MIN_TOPICS:
        raise FitError(
            f"{results_file} has only {len(chances)} topics to fit a calibration on, from training "
            f"interviews with the policy {POLICY}, and it takes {MIN_TOPICS}: "
            "use more --runs in interviewer harness run"
        )
    return CalibrationFit(
        steps=fit_steps(chances),
        topics=len(chances),
        interviews=len(interviews),
        policy=POLICY,
        profiles=sorted({row.profile for row in interviews}),
        source=training.source,
        results_sha256=training.results_sha256,
    )
