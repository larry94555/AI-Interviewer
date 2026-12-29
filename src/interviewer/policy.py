"""Question policies: what to ask next, given the grades so far (FLOW-1 to FLOW-6).

No Claude calls. The harness and the real interview use the same policies.
"""

import logging
import random
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from typing import get_args

from interviewer.accuracy import (
    DEFAULT_SNAPSHOT,
    ScoringSnapshot,
    calibrated_sample_chance,
    next_sample_chance,
    sample_chance,
)
from interviewer.estimate import check_pool
from interviewer.logs import log_event
from interviewer.score import Grade, counted
from interviewer.tree import Claim, Topic, TopicTree, topic_weights

# The most the breadth floor may use of the expected questions.
FLOOR_SHARE = 0.25

# How sure, in percent, the adaptive policy wants to be of a topic before it leaves it (FLOW-9).
TARGET_ACCURACY = 90

# The random term of the adaptive policy raises the gain of a topic by at most this part of it.
VARIETY = 0.1

BREADTH = "breadth at the level where the depth ended"


@dataclass(frozen=True)
class Move:
    """The next question: one claim of one topic."""

    topic_id: str
    claim_id: str
    reason: str  # never holds content: it is logged


# Yields each move and is sent the grade of the answer. It ends when it has nothing left to ask.
Moves = Generator[Move, Grade, None]


class Questions:
    """Draws claims at random, so that those asked are a fair sample, and never one twice."""

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self._open: dict[str, list[Claim]] = {}  # of the topics asked about so far
        self._grades: dict[str, list[Grade]] = {}
        self.unanswered: Topic | None = None  # the last question's topic, if it was Not answered

    def asked(self, topic: Topic) -> bool:
        return topic.id in self._open

    def left(self, topic: Topic) -> bool:
        return bool(self._open.get(topic.id, topic.claims))

    def grades(self, topic: Topic) -> Sequence[Grade]:
        """In the order given, as they count: Not answered is Not met."""
        return self._grades.get(topic.id, ())

    def reachable(self, topic: Topic) -> bool:
        """Whether the topic has a claim left, or one below it that good answers have opened up."""
        return self.left(topic) or (
            "Met" in self.grades(topic) and any(map(self.reachable, topic.subtopics))
        )

    def ask(self, topic: Topic, reason: str) -> Generator[Move, Grade, Grade]:
        """Gives the grade as it counts."""
        claims = self._open.setdefault(topic.id, list(topic.claims))
        claim = claims.pop(self._rng.randrange(len(claims)))
        grade = yield Move(topic.id, claim.id, reason)
        self.unanswered = topic if grade == "Not answered" else None
        self._grades.setdefault(topic.id, []).append(counted(grade))
        return counted(grade)


def adaptive(
    tree: TopicTree,
    rng: random.Random,
    expected: int,
    snapshot: ScoringSnapshot = DEFAULT_SNAPSHOT,
    target: float = TARGET_ACCURACY,
) -> Moves:
    """The recommended policy: the breadth floor, then depth first rounds where they help most.

    It ends when each topic that it may ask about is covered to the target or has no claims left.
    """
    questions = Questions(rng)
    coverage = _Coverage(tree, questions, target, snapshot)
    yield from _breadth_floor(tree, questions, rng, expected)
    while topics := coverage.open_topics():
        new = [topic for topic in tree.topics if topic in topics and not questions.asked(topic)]
        # After a question that got no usable answer, move on to another topic if there is one.
        others = [topic for topic in topics if topic is not questions.unanswered]
        topic = coverage.most_useful(new or others or topics, rng)
        yield from _adaptive_round(topic, questions, coverage, rng)


def _breadth_floor(
    tree: TopicTree, questions: Questions, rng: random.Random, expected: int
) -> Moves:
    """One question on each main topic, in random order, or on as many as the floor has room for."""
    count = min(len(tree.topics), int(expected * FLOOR_SHARE))
    for topic in rng.sample(tree.topics, count):
        yield from questions.ask(topic, "breadth floor")


class _Coverage:
    """How well the answers so far cover each topic, and which topics may be asked about."""

    def __init__(
        self, tree: TopicTree, questions: Questions, target: float, snapshot: ScoringSnapshot
    ) -> None:
        self._tree = tree
        self._questions = questions
        self._target = target
        self._snapshot = snapshot
        self._weights = {weight.topic.id: weight for weight in topic_weights(tree)}
        self._siblings: dict[str, tuple[Topic, ...]] = {}
        for _, topic in tree.walk():
            check_pool(topic)
            self._siblings.update((subtopic.id, topic.subtopics) for subtopic in topic.subtopics)

    def siblings(self, topic: Topic) -> tuple[Topic, ...]:
        """The subtopics beside this one, itself included. None for a main topic."""
        return self._siblings.get(topic.id, ())

    def covered(self, topic: Topic) -> bool:
        """Whether the answers reach the target, by the chance as it is shown.

        Having no claims left is not enough.
        """
        return 100 * calibrated_sample_chance(*self._sample(topic), self._snapshot) >= self._target

    def unsure(self, topic: Topic) -> bool:
        """Whether the topic is not covered and has a claim left to ask about."""
        return self._questions.left(topic) and not self.covered(topic)

    def answered_well(self, topic: Topic) -> bool:
        """Covered, and mastery never broke down: only then its subtopics may be asked about."""
        grades = self._questions.grades(topic)
        broke_down = any(_breaks_down(grades[: n + 1]) for n in range(len(grades)))
        return "Met" in grades and not broke_down and self.covered(topic)

    def open_topics(self) -> list[Topic]:
        """Every topic that may be asked about, is not covered and has a claim left."""
        topics: list[Topic] = []
        waiting: list[Topic] = list(self._tree.topics)
        while waiting:
            topic = waiting.pop()
            if self.unsure(topic):
                topics.append(topic)
            elif self.answered_well(topic):
                waiting += topic.subtopics
        return topics

    def most_useful(self, topics: Sequence[Topic], rng: random.Random) -> Topic:
        """The topic whose next answer is expected to raise the Accuracy Score most."""
        return max(topics, key=lambda topic: self._gain(topic) * (1 + VARIETY * rng.random()))

    def _gain(self, topic: Topic) -> float:
        """An unreached topic counts as a chance of 0.

        The Accuracy Score itself leaves it out, so there a first answer on a new topic mostly
        lowers the average, and a policy that followed it would never open one.
        """
        sample = self._sample(topic)
        now = sample_chance(*sample, self._snapshot)
        return self._weights[topic.id].points * (next_sample_chance(*sample, self._snapshot) - now)

    def _sample(self, topic: Topic) -> tuple[tuple[int, int, int], int, int]:
        grades = self._questions.grades(topic)
        counts = (grades.count("Not met"), grades.count("Partially met"), grades.count("Met"))
        return counts, len(topic.claims), self._weights[topic.id].level


def _breaks_down(grades: Sequence[Grade]) -> bool:
    """Whether mastery broke down at the last of a topic's grades (FLOW-4)."""
    return grades[-1] == "Not met" or list(grades[-2:]) == ["Partially met", "Partially met"]


def _adaptive_round(
    topic: Topic, questions: Questions, coverage: _Coverage, rng: random.Random
) -> Moves:
    """Ask about a topic until it is covered, then go down, until mastery breaks down."""
    reason = "new round"
    while True:
        yield from questions.ask(topic, reason)
        if _breaks_down(questions.grades(topic)):
            break
        if coverage.unsure(topic):
            reason = "not sure enough of this topic yet"
            continue
        subtopics = [subtopic for subtopic in topic.subtopics if coverage.unsure(subtopic)]
        if not subtopics or not coverage.answered_well(topic):
            return
        topic = coverage.most_useful(subtopics, rng)
        reason = "answered well, so one level down"
    siblings = coverage.siblings(topic)
    for sibling in rng.sample(siblings, len(siblings)):
        if questions.left(sibling) and not questions.asked(sibling):
            yield from questions.ask(sibling, BREADTH)


def goal_default(
    tree: TopicTree,
    rng: random.Random,
    expected: int,
    snapshot: ScoringSnapshot = DEFAULT_SNAPSHOT,
    target: float = TARGET_ACCURACY,
) -> Moves:
    """The strategy in Goal.md: a random main topic, depth first, then breadth, and again.

    Every main topic gets a round before any gets another. It ends when every claim that it may
    ask about has been asked. It never looks at the accuracy, so the snapshot and the target
    change nothing.
    """
    questions = Questions(rng)
    while topics := [topic for topic in tree.topics if questions.reachable(topic)]:
        for topic in rng.sample(topics, len(topics)):
            yield from _round(topic, questions, rng)


def _round(topic: Topic, questions: Questions, rng: random.Random) -> Moves:
    """Down from a main topic for as long as the answers are good, then across."""
    siblings: tuple[Topic, ...] = ()  # none for a main topic: the next rounds ask about the others
    reason = "new round"
    while True:
        if questions.left(topic):  # if not, it was answered well before: go on down
            grade = yield from questions.ask(topic, reason)
            if grade == "Partially met" and questions.left(topic):
                grade = yield from questions.ask(topic, "partly known, so asked again")
            if grade != "Met":  # mastery broke down
                break
        subtopics = [subtopic for subtopic in topic.subtopics if questions.reachable(subtopic)]
        if not subtopics:  # the bottom
            break
        siblings = topic.subtopics
        topic = rng.choice(subtopics)
        reason = "answered well, so one level down"
    for sibling in rng.sample(siblings, len(siblings)):
        if sibling is not topic and questions.left(sibling):
            yield from questions.ask(sibling, BREADTH)


# A policy gets the tree, its random numbers, the expected number of questions, the settings of the
# Accuracy Score and the target for it. It must take every random choice from those numbers, so that
# the same grades always give the same moves.
Policy = Callable[[TopicTree, random.Random, int, ScoringSnapshot, float], Moves]

POLICIES: dict[str, Policy] = {"adaptive": adaptive, "goal_default": goal_default}

# The one that real interviews use.
INTERVIEW_POLICY = "adaptive"


class PolicyRun:
    """One interview's moves. The same seed and grades give the same moves again."""

    def __init__(
        self,
        policy: Policy,
        tree: TopicTree,
        seed: int,
        expected: int,
        snapshot: ScoringSnapshot = DEFAULT_SNAPSHOT,
        target: float = TARGET_ACCURACY,
    ) -> None:
        self._policy = policy
        self._tree = tree
        self._seed = seed
        self._expected = expected
        self._snapshot = snapshot
        self._target = target
        self._grades: list[Grade] = []
        self._moves, self.move = self._replay(())  # move: the current one, None at the end

    def answer(self, grade: Grade) -> None:
        """Take the grade of the current move's answer and go to the next move."""
        if self.move is None:
            raise ValueError("the policy has no question left to answer")
        if grade not in get_args(Grade):  # it can come from a model
            raise ValueError(f"unknown grade {grade!r}")
        self._grades.append(grade)
        # Logged here, so that a move the interview had no time for is not in the log.
        log_event(
            logging.INFO,
            "policy.move",
            number=len(self._grades),
            node=self.move.topic_id,
            claims=[self.move.claim_id],
            reason=self.move.reason,
        )
        self.move = send(self._moves, grade)

    def next_moves(self) -> dict[Grade, Move | None]:
        """The move that each possible grade of the current question would lead to."""
        if self.move is None:
            return {}
        return {grade: self._replay([*self._grades, grade])[1] for grade in get_args(Grade)}

    def ahead(self) -> tuple[Moves, Move | None]:
        """The moves from here on and the current one, to try answers out with ``send``.

        This run stays where it is, and nothing is logged.
        """
        return self._replay(self._grades)

    def _replay(self, grades: Sequence[Grade]) -> tuple[Moves, Move | None]:
        """From the start, because a generator cannot be copied."""
        rng = random.Random(f"policy/{self._seed}")
        moves = self._policy(self._tree, rng, self._expected, self._snapshot, self._target)
        move = next(moves, None)
        for grade in grades:
            move = send(moves, grade)
        return moves, move


def send(moves: Moves, grade: Grade) -> Move | None:
    """The move after this grade, None at the end."""
    try:
        return moves.send(grade)
    except StopIteration:
        return None
