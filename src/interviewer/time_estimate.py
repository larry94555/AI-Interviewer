"""How many questions an interview needs to reach a target Accuracy Score (TIME-1).

It plays the rest of the interview many times: the policy picks the questions, and the answers are
drawn from what the answers so far say about each topic. No Claude calls.
"""

import logging
import math
import random
import time
from dataclasses import astuple, dataclass

from interviewer.accuracy import GRADE_ORDER, PRIORS, RunningAccuracy
from interviewer.estimate import UNIFORM_PRIOR
from interviewer.logs import log_event
from interviewer.policy import TARGET_ACCURACY, PolicyRun, send
from interviewer.score import Grade

# How often the rest is played. More gives a steadier estimate and takes longer.
PLAYS = 40


@dataclass(frozen=True)
class QuestionsEstimate:
    """In all, those asked so far included.

    None is a forecast, not a proof: that play, in order of the questions needed, ran out of
    questions before the target. Others can still have reached it.
    """

    expected: int | None  # the median play
    # The plays from low to high are the middle 8 in 10.
    low: int | None
    high: int | None


def estimate_questions(
    run: PolicyRun,
    progress: RunningAccuracy,
    rng: random.Random,
    target: float = TARGET_ACCURACY,
    plays: int = PLAYS,
) -> QuestionsEstimate:
    """How many questions this interview needs until its Accuracy Score is at the target.

    ``progress`` holds the answers that ``run`` has had. Neither is changed.
    """
    start = time.perf_counter()
    needed = sorted(_play(run, progress.copy(), rng, target) for _ in range(plays))
    estimate = QuestionsEstimate(
        expected=_whole(needed[(plays - 1) // 2]),
        low=_whole(needed[plays // 10]),
        high=_whole(needed[plays - 1 - plays // 10]),
    )
    seconds = round(time.perf_counter() - start, 3)
    log_event(
        logging.INFO,
        "time.estimate",
        asked=progress.answers,
        **{name: getattr(estimate, name) for name in ("expected", "low", "high")},
        seconds=seconds,
    )
    return estimate


def _whole(needed: float) -> int | None:
    return None if math.isinf(needed) else int(needed)


def _play(run: PolicyRun, progress: RunningAccuracy, rng: random.Random, target: float) -> float:
    """One way the rest can go: the questions in all until the target, or infinity."""
    # A question policy goes on differently after a skipped question than after a wrong answer, so
    # as many of the wrong grades drawn are skipped ones as so far.
    skipped = progress.unanswered / progress.wrong if progress.wrong else 0
    moves, move = run.ahead()
    while progress.score < target:
        if move is None:
            return math.inf
        grade = _draw(progress, move.topic_id, skipped, rng)
        progress.add(move.topic_id, grade)
        move = send(moves, grade)
    return progress.answers


def _draw(progress: RunningAccuracy, topic_id: str, skipped: float, rng: random.Random) -> Grade:
    """A grade by its chance given the topic's grades so far, the drawn ones included.

    Drawn one after the other like this, they follow the Dirichlet multinomial that the Accuracy
    Score is based on (SCORE-6). ``skipped`` is the share of the wrong ones that are Not answered.
    """
    prior = PRIORS[progress.snapshot.priors].get(progress.level(topic_id), UNIFORM_PRIOR)
    counts = progress.counts(topic_id)
    chances = [value + count for value, count in zip(astuple(prior), counts, strict=True)]
    grade = rng.choices(GRADE_ORDER, chances)[0]
    return "Not answered" if grade == "Not met" and rng.random() < skipped else grade
