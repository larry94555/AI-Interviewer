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
class EstimateAfter:
    asked: int
    estimate: QuestionsEstimate


@dataclass(frozen=True)
class EstimateCheck:
    # The questions until the Accuracy Score first was TARGET_ACCURACY. None if it never was, even
    # with every question that the policy had.
    needed: int | None
    estimates: tuple[EstimateAfter, ...]  # those made before that


def check_estimates(
    policy: str,
    tree: TopicTree,
    candidate: SimulatedCandidate,
    seed: int,
    questions: int,
    snapshot: ScoringSnapshot,
) -> EstimateCheck:
    """``questions`` is the usual length of the interview, which the policy plans with."""
    run = PolicyRun(POLICIES[policy], tree, seed, questions, snapshot)
    progress = RunningAccuracy(tree, snapshot)
    estimates: list[EstimateAfter] = []
    while progress.score < TARGET_ACCURACY:
        if run.move is None:
            return EstimateCheck(None, tuple(estimates))
        asked = progress.answers
        if asked in CHECKPOINTS and asked < questions:
            rng = random.Random(f"estimate/{seed}/{asked}")
            estimates.append(EstimateAfter(asked, estimate_questions(run, progress, rng)))
        move = run.move
        grade = candidate.ask(move.claim_id)[move.claim_id]
        progress.add(move.topic_id, grade)
        run.answer(grade)
    return EstimateCheck(progress.answers, tuple(estimates))
