"""Tier 0 simulator: made up candidates whose true knowledge is known (EVAL-1, EVAL-5).

No Claude calls. The harness uses it to test the question policies and the scores.
"""

import random
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

from interviewer.score import Grade
from interviewer.tree import TopicTree

# What a candidate can truly know of a claim, and so what a grader can say of an answer.
OUTCOMES: tuple[Grade, ...] = ("Not met", "Partially met", "Met")

# The chance of each of OUTCOMES, in that order.
Mix = tuple[float, float, float]

KNOWN: Mix = (0, 0, 1)
UNKNOWN: Mix = (1, 0, 0)
HALF_KNOWN: Mix = (0.25, 0.5, 0.25)  # 50 on average

# For each true outcome, the grades the grader gives. Assumed, not measured: right 9 times in 10,
# and seldom wrong by two steps.
GRADER_NOISE: Mapping[Grade, Mix] = {
    "Not met": (0.90, 0.09, 0.01),
    "Partially met": (0.05, 0.90, 0.05),
    "Met": (0.01, 0.09, 0.90),
}


@dataclass(frozen=True)
class Profile:
    """A kind of candidate."""

    about: str
    # A topic's mix, from its level, whether it is in the candidate's one strong branch, and
    # random numbers.
    mix: Callable[[int, bool, random.Random], Mix]
    # The chance of not answering about a claim that is not fully known.
    evasion: float = 0


def _any_mix(rng: random.Random) -> Mix:
    """Every mix is equally likely, as in the uniform prior of the Accuracy Score."""
    low, high = sorted((rng.random(), rng.random()))
    return low, high - low, 1 - high


PROFILES: dict[str, Profile] = {
    "core_only": Profile(
        "knows every main topic and nothing below them",
        lambda level, strong, rng: KNOWN if level == 1 else UNKNOWN,
    ),
    "one_branch_deep": Profile(
        "knows one main topic with everything below it, and nothing else",
        lambda level, strong, rng: KNOWN if strong else UNKNOWN,
    ),
    "details_without_core": Profile(
        "knows everything below the main topics, but not the main topics",
        lambda level, strong, rng: UNKNOWN if level == 1 else KNOWN,
    ),
    "uniform_partial": Profile(
        "half knows every topic",
        lambda level, strong, rng: HALF_KNOWN,
    ),
    "misconception_prone": Profile(
        "is right about 60% of the claims and wrong about the rest, never in between",
        lambda level, strong, rng: (0.4, 0, 0.6),
    ),
    "evasive": Profile(
        "half knows every topic, and mostly does not answer when not sure",
        lambda level, strong, rng: HALF_KNOWN,
        evasion=0.7,
    ),
    "random": Profile(
        "knows each topic to a different, random degree",
        lambda level, strong, rng: _any_mix(rng),
    ),
}


@dataclass(frozen=True)
class SimulatedCandidate:
    """One candidate, with the grade of every claim fixed before the first question.

    So the grades do not depend on which claims are asked, or in what order.
    """

    truth: Mapping[str, Grade]  # by claim id; never Not answered
    # What the grader would say if every claim were answered; never Not answered. This is what the
    # Accuracy Score predicts, so it is what that score is checked against (EVAL-3).
    full_grades: Mapping[str, Grade]
    # What asking gives: the same, but Not answered for the claims the candidate evades.
    grades: Mapping[str, Grade]

    def ask(self, *claim_ids: str) -> dict[str, Grade]:
        """The grades of these claims. A question policy must see no others."""
        return {claim_id: self.grades[claim_id] for claim_id in claim_ids}


def simulate(
    tree: TopicTree,
    profile: str,
    runs: int,
    seed: int,
    noise: Mapping[Grade, Mix] = GRADER_NOISE,
) -> Iterator[SimulatedCandidate]:
    """One candidate for each run. The same seed gives the same ones, for any number of runs."""
    for run in range(runs):
        yield _candidate(tree, PROFILES[profile], random.Random(f"{seed}/{profile}/{run}"), noise)


def _candidate(
    tree: TopicTree, profile: Profile, rng: random.Random, noise: Mapping[Grade, Mix]
) -> SimulatedCandidate:
    truth: dict[str, Grade] = {}
    full_grades: dict[str, Grade] = {}
    grades: dict[str, Grade] = {}
    strong_topic = rng.choice(tree.topics)
    strong = False
    for level, topic in tree.walk():
        if level == 1:  # its subtopics come right after it
            strong = topic is strong_topic
        mix = profile.mix(level, strong, rng)
        for claim, outcome in zip(
            topic.claims, rng.choices(OUTCOMES, mix, k=len(topic.claims)), strict=True
        ):
            truth[claim.id] = outcome
            evaded = outcome != "Met" and rng.random() < profile.evasion
            grade = rng.choices(OUTCOMES, noise[outcome])[0]
            full_grades[claim.id] = grade
            grades[claim.id] = "Not answered" if evaded else grade
    return SimulatedCandidate(truth, full_grades, grades)
