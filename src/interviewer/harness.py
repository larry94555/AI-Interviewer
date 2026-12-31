"""Many simulated interviews per policy and kind of candidate, one result each (EVAL-3, EVAL-4).

No Claude calls. The results are what the scores are checked against and fitted on.
"""

import json
import logging
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from functools import cache
from itertools import count
from pathlib import Path
from typing import Literal, TextIO

from interviewer.accuracy import (
    DEFAULT_SNAPSHOT,
    RunningAccuracy,
    ScoringSnapshot,
    accuracy,
)
from interviewer.estimate_check import EstimateCheck, check_estimates
from interviewer.locks import LockError, one_at_a_time
from interviewer.logs import log_event, only_warnings
from interviewer.policy import INTERVIEW_POLICY, POLICIES, TARGET_ACCURACY, PolicyRun
from interviewer.score import Grade, mastery_score, topic_scores
from interviewer.simulate import SimulatedCandidate, simulate
from interviewer.tree import TopicTree, synthetic_tree

# Of every 10 runs, the last 3 are held out: nothing may be fitted on them (EVAL-4).
HELD_OUT = (8, 9, 0)

# Far enough apart that the runs of one seed are never those of another.
MAX_RUNS = 1_000_000

# The most topics in a tree: the size that the target for the Mastery Score's error is about (T-2).
MAX_TOPICS = 60

# The estimated number of questions is checked in the held out ones of the first runs only, because
# that takes far longer than the interview itself.
ESTIMATE_RUNS = 200

PUBLISHING_LOCK = "publishing.lock"  # beside the results and the report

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
    pool_counts: tuple[int, int, int]  # the same, if every claim of the topic had been asked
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
    # M*: the Mastery Score if every claim of the reached topics had been asked.
    sampling_reference: float
    # The same if the candidate had also answered every one of them.
    answered_reference: float
    true_mastery: float  # M_true: over every topic, from what the candidate truly knows
    accuracy: float
    snapshot: ScoringSnapshot
    topics: tuple[TopicResult, ...]
    # Only for the policy of real interviews, and the held out ones of the first ESTIMATE_RUNS.
    # Else empty.
    estimate_checks: tuple[EstimateCheck, ...]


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
    grades: dict[str, Grade] = {}
    while policy_run.move is not None and len(grades) < questions:
        answer = candidate.ask(policy_run.move.claim_id)
        grades |= answer
        policy_run.answer(*answer.values())
    check_estimate = (
        policy == INTERVIEW_POLICY and split_of(run) == "held_out" and run <= ESTIMATE_RUNS
    )
    return measure(
        tree,
        candidate,
        grades,
        snapshot,
        policy=policy,
        profile=profile,
        run=run,
        batch_runs=batch_runs,
        batch_seed=batch_seed,
        split=split_of(run),
        seed=seed,
        questions=questions,
        estimate_checks=check_estimates(policy, tree, candidate, seed, questions, snapshot)
        if check_estimate
        else (),
    )


def measure(
    tree: TopicTree,
    candidate: SimulatedCandidate,
    grades: Mapping[str, Grade],
    snapshot: ScoringSnapshot,
    *,
    policy: str,
    profile: str,
    run: int,
    batch_runs: int,
    batch_seed: int,
    split: Split,
    seed: int,
    questions: int,
    estimate_checks: tuple[EstimateCheck, ...] = (),
) -> RunResult:
    """Compare the scores of an interview with what is known of the candidate.

    ``grades``: of the claims asked, in the order asked. ``candidate`` needs the grades of the
    topics that were reached only, but the truth of every claim.
    """
    topic_of = {claim.id: topic.id for _, topic in tree.walk() for claim in topic.claims}
    progress = RunningAccuracy(tree, snapshot)
    questions_to_target = None
    for number, (claim_id, grade) in enumerate(grades.items(), start=1):
        progress.add(topic_of[claim_id], grade)
        if questions_to_target is None and progress.score >= TARGET_ACCURACY:
            questions_to_target = number
    scores = topic_scores(tree, grades)
    result = accuracy(scores, snapshot)
    pool_claims = [c.id for s in scores if s.reached for c in s.weight.topic.claims]
    pools = topic_scores(tree, {claim: candidate.grades[claim] for claim in pool_claims})
    if_answered = topic_scores(tree, {claim: candidate.full_grades[claim] for claim in pool_claims})
    reached_pools = [pool for pool in pools if pool.reached]  # the topics of result, in order
    return RunResult(
        policy=policy,
        profile=profile,
        run=run,
        batch_runs=batch_runs,
        batch_seed=batch_seed,
        split=split,
        seed=seed,
        tree_topics=len(scores),
        questions=questions,
        asked=len(grades),
        questions_to_target=questions_to_target,
        mastery=mastery_score(scores),
        sampling_reference=mastery_score(pools),
        answered_reference=mastery_score(if_answered),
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
        estimate_checks=estimate_checks,
    )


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
def changing_report(report_file: Path) -> Iterator[None]:
    """While no other run changes the report."""
    try:
        report_file.parent.mkdir(parents=True, exist_ok=True)
        with one_at_a_time(report_file.parent / PUBLISHING_LOCK):
            yield
    except LockError as error:
        raise HarnessError(str(error)) from error
    except (OSError, UnicodeDecodeError) as error:
        raise HarnessError(f"cannot change {report_file}: {error}") from error


@contextmanager
def publishing(
    results_file: Path, report_file: Path, keep: Callable[[Path, Path], None]
) -> Iterator[tuple[Path, Path]]:
    """Gives two paths to write to. Their files replace the earlier two once both are complete.

    So an unfinished run changes nothing, and two at the same time cannot mix their rows. The
    earlier report goes first: if publishing fails halfway, there is none, never a wrong one.
    Both files are in the same folder. ``keep`` gets the earlier report and the new one, to take
    over what another command wrote, while no other run changes them.
    """
    folder = results_file.parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder, prefix="unfinished-") as unfinished:
            results = Path(unfinished, results_file.name)
            report = Path(unfinished, report_file.name)
            yield results, report
            with one_at_a_time(folder / PUBLISHING_LOCK):
                keep(report_file, report)
                report_file.unlink(missing_ok=True)
                results.replace(results_file)
                report.replace(report_file)
    except LockError as error:
        raise HarnessError(str(error)) from error
    except OSError as error:
        where = error.filename2 or error.filename or folder
        raise HarnessError(f"cannot write {where}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise HarnessError(f"{report_file} is damaged: move it away and try again") from error
