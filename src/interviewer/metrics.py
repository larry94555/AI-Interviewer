"""How good the scores of simulated interviews are, for each kind of candidate (EVAL-6).

Only held out interviews count, so that nothing is measured on the runs it was fitted on (EVAL-4).
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from statistics import fmean, median_low

from interviewer.accuracy import sample_chance, within_delta
from interviewer.calibration import NOT_CALIBRATED
from interviewer.harness import RunResult
from interviewer.priors import UNIFORM

# The target for the Mastery Score against M*, in points (T-2).
MAX_BIAS = 5
MAX_ERROR = 8

# The target is about interviews of 30 minutes: this many questions (T-15).
T2_QUESTIONS = range(25, 41)

# The target for the confidence in a topic: how far, in points, the share of topics that were
# right may be from the chance that was stated (T-3).
MAX_BAND_GAP = 10
BAND_WIDTH = 10

# With fewer topics, a band of perfect chances would miss the target too often by bad luck. With
# this many, that happens at most about 1 time in 20.
MIN_BAND_TOPICS = 100

ALL_PROFILES = "all profiles"


@dataclass(frozen=True)
class Band:
    """The reached topics whose stated chance (P_t) is in one range of 10 points."""

    topics: int
    stated: float  # their average P_t, in percent
    observed: float  # the percentage whose whole pool did score within delta of the claims asked

    @property
    def judged(self) -> bool:
        return self.topics >= MIN_BAND_TOPICS

    @property
    def meets_target(self) -> bool:
        return abs(self.observed - self.stated) <= MAX_BAND_GAP


@dataclass(frozen=True)
class Metrics:
    """The held out interviews of one policy with one kind of candidate, or with all kinds."""

    policy: str
    profile: str
    interviews: int
    bias: float  # the average of the Mastery Score minus M*
    error: float  # the average distance between the two
    reached_target: int  # the interviews whose Accuracy Score reached the target
    # The median number of questions that took, over all interviews. None if fewer than half did.
    questions_to_target: int | None
    bands: tuple[Band, ...]  # from low to high, without the empty ones
    # Topics that no open claim could move, so they are right by definition: they are in no band,
    # where they would hide the mistakes of the others.
    certain_topics: int
    # The bands of the same topics if their chances were not calibrated, and if they were worked
    # out with the uniform prior besides: they show what each step of the method changes.
    uncalibrated_bands: tuple[Band, ...]
    uniform_bands: tuple[Band, ...]

    @property
    def bias_meets_target(self) -> bool:
        return abs(self.bias) <= MAX_BIAS

    @property
    def error_meets_target(self) -> bool:
        return self.error <= MAX_ERROR

    @property
    def judged_bands(self) -> tuple[Band, ...]:
        return tuple(band for band in self.bands if band.judged)

    @property
    def bands_meet_target(self) -> bool | None:
        """None if it is not known: the target is about every band, also those not judged."""
        if not all(band.meets_target for band in self.judged_bands):
            return False
        return True if self.bands and len(self.judged_bands) == len(self.bands) else None


def average_gap(bands: Sequence[Band]) -> float | None:
    """How far, in points, the chance stated for a topic is from how often its band was right.

    The average over all topics, so a band counts by its size, also one that is not judged.
    """
    if not bands:
        return None
    off = math.fsum(band.topics * abs(band.observed - band.stated) for band in bands)
    return off / sum(band.topics for band in bands)


class GroupedMetrics:
    """Takes the results batch by batch and keeps only the held out ones."""

    def __init__(self) -> None:
        self._held_out: dict[str, dict[str, list[RunResult]]] = {}  # by policy, then profile

    def add(self, results: Iterable[RunResult]) -> None:
        for result in results:
            if result.split == "held_out":
                profiles = self._held_out.setdefault(result.policy, {})
                profiles.setdefault(result.profile, []).append(result)

    def groups(self) -> list[Metrics]:
        """For each policy, one for each profile and, if there are more, one for all of them."""
        groups = []
        for policy, profiles in self._held_out.items():
            groups += [_metrics(policy, name, results) for name, results in profiles.items()]
            if len(profiles) > 1:
                together = [result for results in profiles.values() for result in results]
                groups.append(_metrics(policy, ALL_PROFILES, together))
        return groups


def _metrics(policy: str, profile: str, results: Sequence[RunResult]) -> Metrics:
    gaps = [result.mastery - result.sampling_reference for result in results]
    needed = [
        math.inf if result.questions_to_target is None else result.questions_to_target
        for result in results
    ]
    median = median_low(needed)
    chances: list[tuple[float, bool]] = []  # what was stated, and whether it was right
    uncalibrated: list[tuple[float, bool]] = []
    uniform_chances: list[tuple[float, bool]] = []
    certain = 0
    for result in results:
        uniform = replace(result.snapshot, priors=UNIFORM, calibration=NOT_CALIBRATED)
        for topic in result.topics:
            if topic.certain:
                certain += 1
                continue
            _, partially_met, met = topic.pool_counts
            pool_size = sum(topic.pool_counts)
            right = within_delta(
                topic.counts, partially_met + 2 * met, pool_size, result.snapshot.delta
            )
            chances.append((topic.accuracy, right))
            sample = (topic.counts, pool_size, topic.level)
            uncalibrated.append((100 * sample_chance(*sample, result.snapshot), right))
            uniform_chances.append((100 * sample_chance(*sample, uniform), right))
    return Metrics(
        policy=policy,
        profile=profile,
        interviews=len(results),
        bias=fmean(gaps),
        error=fmean(map(abs, gaps)),
        reached_target=sum(map(math.isfinite, needed)),
        questions_to_target=None if math.isinf(median) else int(median),
        bands=_bands(chances),
        certain_topics=certain,
        uncalibrated_bands=_bands(uncalibrated),
        uniform_bands=_bands(uniform_chances),
    )


def _bands(chances: Iterable[tuple[float, bool]]) -> tuple[Band, ...]:
    bands: dict[int, list[tuple[float, bool]]] = {}
    for stated, right in chances:
        # 100 can be one just below it, rounded: it belongs in the top band.
        band = min(int(stated // BAND_WIDTH), 100 // BAND_WIDTH - 1)
        bands.setdefault(band, []).append((stated, right))
    return tuple(
        Band(
            topics=len(topics),
            stated=fmean(stated for stated, _ in topics),
            observed=100 * fmean(right for _, right in topics),
        )
        for _, topics in sorted(bands.items())
    )
