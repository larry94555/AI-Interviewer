"""Checks the estimated number of questions against the number really needed (TIME-1).

The simulated interview goes on after its usual end, until the target or its last question, so that
the number needed is known also when it is more than an interview has.
"""

import random
from dataclasses import dataclass

from interviewer.accuracy import RunningAccuracy, ScoringSnapshot
from interviewer.policy import POLICIES, TARGET_ACCURACY, PolicyRun
from interviewer.simulate import SimulatedCandidate
from interviewer.time_estimate import QuestionsEstimate, estimate_questions
from interviewer.tree import TopicTree

# An estimate is made after this many questions, if the interview is that long.
CHECKPOINTS = (0, 10, 20)


@dataclass(frozen=True)
class EstimateCheck:
    """An estimate made while the Accuracy Score was below the target, and what came true."""

    asked: int  # the questions asked by then
    estimate: QuestionsEstimate
    # The questions, in all, until the score was next at TARGET_ACCURACY. None if it no longer was,
    # even with every question that the policy had.
    needed: int | None


def check_estimates(
    policy: str,
    tree: TopicTree,
    candidate: SimulatedCandidate,
    seed: int,
    questions: int,
    snapshot: ScoringSnapshot,
) -> tuple[EstimateCheck, ...]:
    """``questions`` is the usual length of the interview, which the policy plans with.

    The score can fall below the target again when a new topic is opened. So an interview that was
    there before a checkpoint can still get an estimate at it.
    """
    run = PolicyRun(POLICIES[policy], tree, seed, questions, snapshot)
    progress = RunningAccuracy(tree, snapshot)
    checkpoints = [asked for asked in CHECKPOINTS if asked < questions]
    checks: list[EstimateCheck] = []
    waiting: list[tuple[int, QuestionsEstimate]] = []  # made, and not at the target since
    while run.move is not None and (waiting or progress.answers <= checkpoints[-1]):
        asked = progress.answers
        if asked in checkpoints and progress.score < TARGET_ACCURACY:
            rng = random.Random(f"estimate/{seed}/{asked}")
            waiting.append((asked, estimate_questions(run, progress, rng)))
        move = run.move
        grade = candidate.ask(move.claim_id)[move.claim_id]
        progress.add(move.topic_id, grade)
        run.answer(grade)
        if progress.score >= TARGET_ACCURACY:
            checks += [EstimateCheck(*made, progress.answers) for made in waiting]
            waiting = []
    return (*checks, *(EstimateCheck(*made, None) for made in waiting))
