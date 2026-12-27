import json
import random
from collections import Counter
from dataclasses import astuple
from itertools import product
from pathlib import Path

import pytest

from interviewer.accuracy import (
    DEFAULT_SNAPSHOT,
    GRADE_ORDER,
    PRIORS,
    RunningAccuracy,
    accuracy,
)
from interviewer.cli import main
from interviewer.estimate_check import check_estimates
from interviewer.harness import ESTIMATE_RUNS, run_batch
from interviewer.policy import INTERVIEW_POLICY, POLICIES, Move, Moves, PolicyRun
from interviewer.score import Grade, topic_scores
from interviewer.simulate import PROFILES, simulate
from interviewer.time_estimate import estimate_questions
from interviewer.tree import TopicTree, synthetic_tree

SEED = 1_000_001_002  # a tree of the harness


def _start(tree: TopicTree, seed: int = 1) -> tuple[PolicyRun, RunningAccuracy]:
    return PolicyRun(POLICIES[INTERVIEW_POLICY], tree, seed, 30), RunningAccuracy(tree)


def _answer(run: PolicyRun, progress: RunningAccuracy, *grades: Grade) -> None:
    for grade in grades:
        assert run.move is not None
        progress.add(run.move.topic_id, grade)
        run.answer(grade)


def _one_topic() -> TopicTree:
    """A tree with a single topic, of 8 claims."""
    tree = synthetic_tree(1)
    topic = tree.topics[0]
    claims = tuple(
        topic.claims[0].model_copy(update={"id": f"{topic.id}-c{n}"}) for n in range(1, 9)
    )
    only = topic.model_copy(update={"claims": claims, "subtopics": ()})
    return tree.model_copy(update={"topics": (only,)})


def _exact_chances(tree: TopicTree, known: tuple[Grade, ...]) -> dict[int, float]:
    """For each number of questions, the chance that it is the number needed.

    From every way the open claims of the only topic can be graded.
    """
    (topic,) = tree.topics
    prior = astuple(PRIORS[DEFAULT_SNAPSHOT.priors][1])
    chances: dict[int, float] = {}
    for rest in product(GRADE_ORDER, repeat=len(topic.claims) - len(known)):
        grades = [*known, *rest]
        chance = 1.0
        for n in range(len(known), len(grades)):
            weights = [p + grades[:n].count(g) for p, g in zip(prior, GRADE_ORDER, strict=True)]
            chance *= weights[GRADE_ORDER.index(grades[n])] / sum(weights)
        for asked in range(len(known), len(grades) + 1):
            given = {c.id: g for c, g in zip(topic.claims, grades[:asked], strict=False)}
            if accuracy(topic_scores(tree, given)).score >= 90:
                chances[asked] = chances.get(asked, 0) + chance
                break
    assert sum(chances.values()) == pytest.approx(1)
    return chances


@pytest.mark.parametrize("known", [(), ("Met",), ("Not met", "Met")])
def test_the_estimate_agrees_with_every_way_the_rest_can_go(known: tuple[Grade, ...]) -> None:
    tree = _one_topic()
    run, progress = _start(tree)
    _answer(run, progress, *known)
    estimate = estimate_questions(run, progress, random.Random(1), plays=4000)
    chances = _exact_chances(tree, known)
    for number, share in ((estimate.low, 0.1), (estimate.expected, 0.5), (estimate.high, 0.9)):
        assert number is not None
        below = sum(chance for asked, chance in chances.items() if asked < number)
        # The number is where the chances added up pass the share, give or take some luck.
        assert below - 0.03 <= share <= below + chances[number] + 0.03


def test_the_estimate_changes_nothing_and_is_the_same_again() -> None:
    run, progress = _start(synthetic_tree(SEED))
    _answer(run, progress, "Met", "Not met", "Partially met")
    move, score = run.move, progress.score
    first = estimate_questions(run, progress, random.Random(1))
    assert (run.move, progress.score, progress.answers) == (move, score, 3)
    assert estimate_questions(run, progress, random.Random(1)) == first
    assert first.low is not None and first.expected is not None and first.high is not None
    assert 3 < first.low <= first.expected <= first.high


def test_at_the_target_no_more_questions_are_needed() -> None:
    run, progress = _start(_one_topic())
    for _ in range(7):
        _answer(run, progress, "Met")
    assert progress.score >= 90
    assert astuple(estimate_questions(run, progress, random.Random(1))) == (7, 7, 7)


def test_skipped_questions_do_not_mean_never() -> None:
    """They count as wrong, so they too say something about a topic."""
    run, progress = _start(synthetic_tree(SEED))
    for _ in range(10):
        _answer(run, progress, "Not answered")
    assert estimate_questions(run, progress, random.Random(1)).expected is not None


@pytest.mark.parametrize("profile", PROFILES)
def test_the_running_accuracy_is_the_accuracy_score(profile: str) -> None:
    tree = synthetic_tree(SEED)
    (candidate,) = simulate(tree, profile, 1, SEED)
    run, progress = _start(tree, SEED)
    grades: dict[str, Grade] = {}
    for _ in range(30):
        assert run.move is not None
        grade = candidate.grades[run.move.claim_id]
        grades[run.move.claim_id] = grade
        earlier, before = progress.copy(), progress.score
        _answer(run, progress, grade)
        assert progress.score == pytest.approx(accuracy(topic_scores(tree, grades)).score)
        assert (earlier.score, earlier.answers) == (before, len(grades) - 1)


def test_the_number_needed_can_be_more_than_an_interview_has() -> None:
    longer = 0
    for result in run_batch(INTERVIEW_POLICY, "core_only", 10, 12, 1):
        if result.split == "training":
            assert result.estimate_checks == ()
            continue
        # Not one after 20 questions, because these interviews have only 12.
        assert [check.asked for check in result.estimate_checks] == [0, 10]
        needed = result.estimate_checks[0].needed
        assert needed is not None
        if result.questions_to_target is None:
            assert needed > 12
            longer += 1
        else:
            assert needed == result.questions_to_target
    assert longer > 0


def _checks(profile: str, seed: int) -> dict[int, int | None]:
    """The number needed after each estimate."""
    tree = synthetic_tree(seed)
    (candidate,) = simulate(tree, profile, 1, seed)
    checks = check_estimates(INTERVIEW_POLICY, tree, candidate, seed, 30, DEFAULT_SNAPSHOT)
    return {check.asked: check.needed for check in checks}


def test_an_estimate_made_after_falling_below_the_target_is_checked_too() -> None:
    # At the target after 19 questions, below it after 20, there again after 21.
    assert _checks("details_without_core", 1_000_001_804) == {0: 19, 10: 19, 20: 21}


@pytest.mark.parametrize(
    ("so_far", "least", "most"),
    [
        (("Not met", "Not met", "Met"), 0, 0),
        (("Not met", "Not answered", "Met"), 0.4, 0.6),
        (("Not answered", "Not answered", "Met"), 1, 1),
    ],
)
def test_the_plays_skip_as_large_a_share_of_the_wrong_answers_as_so_far(
    so_far: tuple[Grade, ...], least: float, most: float
) -> None:
    """The policy goes on differently after a skipped question, so the plays need them too."""
    seen: Counter[Grade] = Counter()

    def policy(tree: TopicTree, *_: object) -> Moves:
        for number, claim in enumerate(tree.topics[0].claims):
            grade = yield Move(tree.topics[0].id, claim.id, "")
            if number >= len(so_far):
                seen[grade] += 1

    tree = _one_topic()
    run, progress = PolicyRun(policy, tree, 1, 30), RunningAccuracy(tree)
    _answer(run, progress, *so_far)
    estimate_questions(run, progress, random.Random(1), plays=400)
    wrong = seen["Not met"] + seen["Not answered"]
    assert wrong > 100
    assert least <= seen["Not answered"] / wrong <= most


def _six_questions(tree: TopicTree, *_: object) -> Moves:
    """A policy that runs out of questions early."""
    topic = tree.topics[0]
    for claim in topic.claims[:6]:
        yield Move(topic.id, claim.id, "")


def test_an_interview_that_never_gets_there_needs_no_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(POLICIES, INTERVIEW_POLICY, _six_questions)
    assert _checks("random", SEED) == {0: None}


def test_the_median_play_can_be_never_while_others_get_there() -> None:
    tree = _one_topic()
    run, progress = PolicyRun(_six_questions, tree, 1, 30), RunningAccuracy(tree)
    estimate = estimate_questions(run, progress, random.Random(1))
    assert estimate.expected is None
    assert estimate.low is not None


def test_only_the_policy_of_real_interviews_is_checked() -> None:
    results = list(run_batch("goal_default", "random", 10, 5, 1))
    assert [result.estimate_checks for result in results] == [()] * 10


def test_only_the_first_runs_are_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ESTIMATE_RUNS == 200
    monkeypatch.setattr("interviewer.harness.ESTIMATE_RUNS", 9)
    results = run_batch(INTERVIEW_POLICY, "random", 20, 5, 1)
    assert [result.run for result in results if result.estimate_checks] == [8, 9]


def test_an_estimate_is_logged_but_not_those_of_the_harness(
    isolated_home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    command = ["harness", "run", "--policy", "adaptive", "--profile", "random"]
    assert main([*command, "--runs", "8", "--questions", "5"]) == 0
    log = isolated_home / "ai-interviewer-data" / "logs" / "interviewer.log"
    assert "time.estimate" not in log.read_text("utf-8")
    run, progress = _start(synthetic_tree(SEED))
    estimate = estimate_questions(run, progress, random.Random(1))
    entry = json.loads(log.read_text("utf-8").splitlines()[-1])
    assert (entry["event"], entry["asked"]) == ("time.estimate", 0)
    assert (entry["low"], entry["expected"], entry["high"]) == (
        estimate.low,
        estimate.expected,
        estimate.high,
    )
    assert entry["seconds"] < 5
