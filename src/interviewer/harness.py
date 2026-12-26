"""Many simulated interviews per policy and kind of candidate, one result each (EVAL-3, EVAL-4).

No Claude calls. The results are what the scores are checked against and fitted on.
"""

import json
import logging
import sqlite3
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from functools import cache
from itertools import count
from pathlib import Path
from typing import Literal, TextIO

from interviewer.accuracy import (
    DEFAULT_SNAPSHOT,
    ScoringSnapshot,
    accuracy,
    average_chance,
    calibrated_sample_chance,
)
from interviewer.logs import log_event, only_warnings
from interviewer.policy import POLICIES, TARGET_ACCURACY, PolicyRun
from interviewer.score import Grade, mastery_score, topic_scores
from interviewer.simulate import simulate
from interviewer.tree import TopicTree, synthetic_tree, topic_weights

# Of every 10 runs, the last 3 are held out: nothing may be fitted on them (EVAL-4).
HELD_OUT = (8, 9, 0)

# Far enough apart that the runs of one seed are never those of another.
MAX_RUNS = 1_000_000

# The most topics in a tree: the size that the target for the Mastery Score's error is about (T-2).
MAX_TOPICS = 60

# How long to wait for another run that is publishing its files. That takes it far less.
LOCK_SECONDS = 10.0

Split = Literal["training", "held_out"]


class HarnessError(Exception):
    """The results cannot be saved. The message is written for the user."""


@dataclass(frozen=True)
class TopicResult:
    """A topic that was reached. The scores and the accuracy go from 0 to 100."""

    topic: str
    level: int
    points: float  # what the topic counts for
    counts: tuple[int, int, int]  # the answers graded Not met, Partially met and Met
    pool_counts: tuple[int, int, int]  # the same, if every claim of the topic had a grade
    score: float
    pool_score: float
    accuracy: float  # P_t in percent: how sure it is that pool_score is close to score
    certain: bool  # no grades of the open claims could move it; an accuracy of 100 can't tell


@dataclass(frozen=True)
class RunResult:
    """One simulated interview. Nothing is rounded."""

    policy: str
    profile: str
    run: int  # from 1
    # The settings of the whole ``harness run``, the same in every result, to run it again.
    batch_runs: int
    batch_seed: int
    split: Split
    # Of this run alone: with the same questions, priors and calibration, ``harness
    # replay`` shows it again.
    seed: int
    tree_topics: int  # in the whole tree, reached or not
    questions: int  # the length of the interview
    asked: int  # below questions when the policy ended the interview
    # How many questions it took until the Accuracy Score first was TARGET_ACCURACY, if it ever was.
    questions_to_target: int | None
    mastery: float
    # M*: the Mastery Score if every claim of the reached topics had a grade.
    sampling_reference: float
    true_mastery: float  # M_true: over every topic, from what the candidate truly knows
    accuracy: float
    snapshot: ScoringSnapshot
    topics: tuple[TopicResult, ...]


def split_of(run: int) -> Split:
    """By the number of the run alone, so that more runs never move one to the other side.

    A run has the same tree for every policy and profile, and so no held out tree is trained on.
    """
    return "held_out" if run % 10 in HELD_OUT else "training"


def run_batch(
    policy: str,
    profile: str,
    runs: int,
    questions: int,
    seed: int,
    snapshot: ScoringSnapshot = DEFAULT_SNAPSHOT,
) -> Iterator[RunResult]:
    """The interviews of one policy with one kind of candidate."""
    start = time.perf_counter()
    batch = {"policy": policy, "profile": profile, "runs": runs}
    log_event(logging.INFO, "harness.batch.start", **batch, questions=questions, seed=seed)
    for run in range(1, runs + 1):
        with only_warnings():  # else thousands of interviews push all else out of the log
            result = _interview(policy, profile, run, runs, questions, seed, snapshot)
        yield result
    seconds = round(time.perf_counter() - start, 3)
    log_event(logging.INFO, "harness.batch.end", **batch, seconds=seconds)


@cache  # every policy and profile asks for the same ones
def _run_seed(seed: int, run: int) -> int:
    """The run's first seed that gives a tree of at most ``MAX_TOPICS``: about 1 in 8 does."""
    first = (seed * MAX_RUNS + run) * 1000
    return next(s for s in count(first) if _size(synthetic_tree(s)) <= MAX_TOPICS)


def _size(tree: TopicTree) -> int:
    return sum(1 for _ in tree.walk())


def _interview(
    policy: str,
    profile: str,
    run: int,
    batch_runs: int,
    questions: int,
    batch_seed: int,
    snapshot: ScoringSnapshot,
) -> RunResult:
    seed = _run_seed(batch_seed, run)
    tree = synthetic_tree(seed)
    (candidate,) = simulate(tree, profile, 1, seed)
    policy_run = PolicyRun(POLICIES[policy], tree, seed, questions, snapshot)
    progress = _Progress(tree, snapshot)
    questions_to_target = None
    grades: dict[str, Grade] = {}
    while policy_run.move is not None and len(grades) < questions:
        move = policy_run.move
        answer = candidate.ask(move.claim_id)
        grades |= answer
        progress.add(move.topic_id, answer[move.claim_id])
        if questions_to_target is None and progress.accuracy() >= TARGET_ACCURACY:
            questions_to_target = len(grades)
        policy_run.answer(*answer.values())
    scores = topic_scores(tree, grades)
    result = accuracy(scores, snapshot)
    # The claims asked have the same grade in full_grades, except those Not answered, which have
    # none that counts. A topic with only such answers was not reached: it stays at 0.
    pool_grades = {
        claim.id: candidate.full_grades[claim.id]
        for score in scores
        if score.reached
        for claim in score.weight.topic.claims
    }
    pools = topic_scores(tree, pool_grades)
    reached_pools = [pool for pool in pools if pool.reached]  # the topics of result, in order
    return RunResult(
        policy=policy,
        profile=profile,
        run=run,
        batch_runs=batch_runs,
        batch_seed=batch_seed,
        split=split_of(run),
        seed=seed,
        tree_topics=len(scores),
        questions=questions,
        asked=len(grades),
        questions_to_target=questions_to_target,
        mastery=mastery_score(scores),
        sampling_reference=mastery_score(pools),
        true_mastery=mastery_score(topic_scores(tree, candidate.truth)),
        accuracy=result.score,
        snapshot=result.snapshot,
        topics=tuple(
            TopicResult(
                topic=topic.score.weight.topic.id,
                level=topic.score.weight.level,
                points=topic.score.weight.points,
                counts=topic.score.counts,
                pool_counts=pool.counts,
                score=100 * topic.score.score,
                pool_score=100 * pool.score,
                accuracy=100 * topic.chance,
                certain=topic.certain,
            )
            for topic, pool in zip(result.topics, reached_pools, strict=True)
        ),
    )


class _Progress:
    """The Accuracy Score after each answer. ``accuracy`` gives the same, but far more slowly."""

    def __init__(self, tree: TopicTree, snapshot: ScoringSnapshot) -> None:
        self._snapshot = snapshot
        self._weights = {weight.topic.id: weight for weight in topic_weights(tree)}
        self._grades: dict[str, list[Grade]] = {}
        self._topics: dict[str, tuple[float, float]] = {}  # the points and P_t of those reached

    def add(self, topic_id: str, grade: Grade) -> None:
        if grade == "Not answered":
            return
        grades = self._grades.setdefault(topic_id, [])
        grades.append(grade)
        counts = (grades.count("Not met"), grades.count("Partially met"), grades.count("Met"))
        weight = self._weights[topic_id]
        size = len(weight.topic.claims)
        chance = calibrated_sample_chance(counts, size, weight.level, self._snapshot)
        self._topics[topic_id] = (weight.points, chance)

    def accuracy(self) -> float:
        return average_chance(self._topics.values())


def save_batches(
    lines: TextIO,
    policies: Sequence[str],
    profiles: Sequence[str],
    runs: int,
    questions: int,
    seed: int,
    snapshot: ScoringSnapshot = DEFAULT_SNAPSHOT,
) -> Iterator[list[RunResult]]:
    """Run every policy with every profile and yield each batch once it is written.

    One JSON object on each line, one for each run.
    """
    for policy in policies:
        for profile in profiles:
            results = []
            for result in run_batch(policy, profile, runs, questions, seed, snapshot):
                lines.write(json.dumps(asdict(result)) + "\n")
                results.append(result)
            yield results


@contextmanager
def publishing(results_file: Path, report_file: Path) -> Iterator[tuple[Path, Path]]:
    """Gives two paths to write to. Their files replace the earlier two once both are complete.

    So an unfinished run changes nothing, and two at the same time cannot mix their rows. The
    earlier report goes first: if publishing fails halfway, there is none, never a wrong one.
    Both files are in the same folder.
    """
    folder = results_file.parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder, prefix="unfinished-") as unfinished:
            results = Path(unfinished, results_file.name)
            report = Path(unfinished, report_file.name)
            yield results, report
            with _one_at_a_time(folder / "publishing.lock"):
                report_file.unlink(missing_ok=True)
                results.replace(results_file)
                report.replace(report_file)
    except OSError as error:
        where = error.filename2 or error.filename or folder
        raise HarnessError(f"cannot write {where}: {error.strerror}") from error


@contextmanager
def _one_at_a_time(lock_file: Path) -> Iterator[None]:
    """Wait until no other process is in here, so that the files of two runs cannot mix.

    The lock is that of an empty SQLite database, which works the same on Windows and Linux. The
    system lets go of it when a process ends, however it ends, so the file itself can stay.
    """
    try:
        with closing(sqlite3.connect(lock_file, LOCK_SECONDS, isolation_level=None)) as lock:
            lock.execute("BEGIN EXCLUSIVE")
            yield
    except sqlite3.Error as error:
        raise HarnessError(f"cannot lock {lock_file}: {error}") from error
