"""Question policies: what to ask next, given the grades so far (FLOW-1, FLOW-2, FLOW-6).

No Claude calls. The harness and the real interview use the same policies.
"""

import logging
import random
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from typing import get_args

from interviewer.logs import log_event
from interviewer.score import Grade
from interviewer.tree import Claim, Topic, TopicTree

# The most the breadth floor may use of the expected questions.
FLOOR_SHARE = 0.25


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
        self._answered_well: set[str] = set()  # the topics with an answer that was Met

    def left(self, topic: Topic) -> bool:
        return bool(self._open.get(topic.id, topic.claims))

    def reachable(self, topic: Topic) -> bool:
        """Whether the topic has a claim left, or one below it that good answers have opened up."""
        return self.left(topic) or (
            topic.id in self._answered_well and any(map(self.reachable, topic.subtopics))
        )

    def ask(self, topic: Topic, reason: str) -> Generator[Move, Grade, Grade]:
        claims = self._open.setdefault(topic.id, list(topic.claims))
        claim = claims.pop(self._rng.randrange(len(claims)))
        grade = yield Move(topic.id, claim.id, reason)
        if grade == "Met":
            self._answered_well.add(topic.id)
        return grade


def breadth_floor(tree: TopicTree, rng: random.Random, expected: int) -> Moves:
    """One question on each main topic, in random order, or on as many as the floor has room for."""
    questions = Questions(rng)
    count = min(len(tree.topics), int(expected * FLOOR_SHARE))
    for topic in rng.sample(tree.topics, count):
        yield from questions.ask(topic, "breadth floor")


def goal_default(tree: TopicTree, rng: random.Random, expected: int) -> Moves:
    """The strategy in Goal.md: a random main topic, depth first, then breadth, and again.

    Every main topic gets a round before any gets another. It ends when every claim that it may
    ask about has been asked.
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
            if grade == "Not answered":  # says nothing about mastery: on to the next round
                return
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
            yield from questions.ask(sibling, "breadth at the level where the depth ended")


# A policy gets the tree, its random numbers and the expected number of questions. It must take
# every random choice from those numbers, so that the same grades always give the same moves.
Policy = Callable[[TopicTree, random.Random, int], Moves]

POLICIES: dict[str, Policy] = {
    "goal_default": goal_default,
    "breadth_floor": breadth_floor,  # only the first part of the recommended policy
}


class PolicyRun:
    """One interview's moves. The same seed and grades give the same moves again."""

    def __init__(self, policy: Policy, tree: TopicTree, seed: int, expected: int) -> None:
        self._policy = policy
        self._tree = tree
        self._seed = seed
        self._expected = expected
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
        self.move = _send(self._moves, grade)

    def next_moves(self) -> dict[Grade, Move | None]:
        """The move that each possible grade of the current question would lead to."""
        if self.move is None:
            return {}
        return {grade: self._replay([*self._grades, grade])[1] for grade in get_args(Grade)}

    def _replay(self, grades: Sequence[Grade]) -> tuple[Moves, Move | None]:
        """From the start, because a generator cannot be copied."""
        rng = random.Random(f"policy/{self._seed}")
        moves = self._policy(self._tree, rng, self._expected)
        move = next(moves, None)
        for grade in grades:
            move = _send(moves, grade)
        return moves, move


def _send(moves: Moves, grade: Grade) -> Move | None:
    try:
        return moves.send(grade)
    except StopIteration:
        return None
