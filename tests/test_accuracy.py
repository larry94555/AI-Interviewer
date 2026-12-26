import itertools
import json
import math
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from interviewer.accuracy import (
    PRIORS,
    Accuracy,
    ScoringSnapshot,
    accuracy,
    next_sample_chance,
    sample_chance,
)
from interviewer.cli import main
from interviewer.estimate import GradePrior
from interviewer.score import Grade, topic_scores
from interviewer.tree import TopicTree

N: Grade = "Not met"
P: Grade = "Partially met"
M: Grade = "Met"
HALF_POINTS = {N: 0, P: 1, M: 2}
UNIFORM = ScoringSnapshot(priors="uniform")  # can be worked out by hand


def _topic(id_: str, pool_size: int, importance: float = 1) -> dict[str, Any]:
    source = {"file": "a.md", "page": 1}
    claims = [
        {"id": f"{id_}-c{n}", "text": "It is so.", "source": source, "difficulty": "easy"}
        for n in range(1, pool_size + 1)
    ]
    return {"id": id_, "title": id_, "claims": claims, "importance": importance}


def _tree(*topics: dict[str, Any]) -> TopicTree:
    return TopicTree.model_validate_json(json.dumps({"topics": topics}))


def _one_topic(pool_size: int, *grades: Grade, delta: float = 10) -> Accuracy:
    given = {f"A-c{n}": grade for n, grade in enumerate(grades, start=1)}
    scores = topic_scores(_tree(_topic("A", pool_size)), given)
    return accuracy(scores, ScoringSnapshot(priors="uniform", delta=delta))


def _by_brute_force(pool_size: int, grades: tuple[Grade, ...], delta: int) -> Fraction:
    """Goes through every way the other claims could be graded, in exact fractions.

    Each grade is as likely as its share of the grades before it, with one of each to start.
    """
    sample = Fraction(sum(HALF_POINTS[grade] for grade in grades), 2 * len(grades))
    within = Fraction(0)
    for others in itertools.product((N, P, M), repeat=pool_size - len(grades)):
        seen, chance = [N, P, M, *grades], Fraction(1)
        for grade in others:
            chance *= Fraction(seen.count(grade), len(seen))
            seen.append(grade)
        pool = Fraction(sum(HALF_POINTS[grade] for grade in (*grades, *others)), 2 * pool_size)
        if abs(pool - sample) <= Fraction(delta, 100):
            within += chance
    return within


@pytest.mark.parametrize("delta", [5, 10, 20])
@pytest.mark.parametrize("pool_size", [5, 6])
def test_the_chance_agrees_with_brute_force(pool_size: int, delta: int) -> None:
    """For every set of answers, also where a pool score is exactly delta points away."""
    for asked in range(1, pool_size + 1):
        for grades in itertools.combinations_with_replacement((N, P, M), asked):
            [topic] = _one_topic(pool_size, *grades, delta=delta).topics
            expected = float(_by_brute_force(pool_size, grades, delta))
            assert topic.chance == pytest.approx(expected, rel=1e-12, abs=0), grades


@pytest.mark.parametrize("asked", range(5))
def test_the_chance_expected_after_the_next_answer(asked: int) -> None:
    """Against the score itself, for every set of answers on a pool of 5."""
    for grades in itertools.combinations_with_replacement((N, P, M), asked):
        seen = [N, P, M, *grades]
        expected = math.fsum(
            seen.count(grade) / len(seen) * _one_topic(5, *grades, grade).topics[0].chance
            for grade in (N, P, M)
        )
        counts = (grades.count(N), grades.count(P), grades.count(M))
        assert next_sample_chance(counts, 5, 1, UNIFORM) == pytest.approx(expected)


def test_a_sample_chance_uses_the_prior_of_its_level(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PRIORS, "test", {2: GradePrior(1, 1, 50)})
    snapshot = ScoringSnapshot(priors="test")
    assert sample_chance((0, 0, 0), 9, 2, snapshot) == 0
    assert sample_chance((0, 0, 2), 9, 2, snapshot) > sample_chance((0, 0, 2), 9, 1, snapshot)
    met_is_likely = next_sample_chance((0, 0, 1), 9, 2, snapshot)
    assert met_is_likely == pytest.approx(sample_chance((0, 0, 2), 9, 2, snapshot), abs=0.05)


def test_two_answers_worked_out_by_hand() -> None:
    """Met and Partially met score 75, so 7 or 8 of the pool's 10 half points are within 10 points.

    That takes 4 or 5 half points from the 3 other claims: 9 and 6 of the 35 weighted ways.
    """
    assert _one_topic(5, M, P).score == pytest.approx(100 * 15 / 35)


def test_no_answers_give_0() -> None:
    scores = topic_scores(_tree(_topic("A", 5)), {"A-c1": "Not answered"})
    result = accuracy(scores)
    assert (result.topics, result.score, result.reported()) == ((), 0, 0)


@pytest.mark.parametrize("pool_size", range(5, 16))
@pytest.mark.parametrize("grade", [N, P, M])
def test_the_first_answer_gives_more_than_0(pool_size: int, grade: Grade) -> None:
    assert 0 < _one_topic(pool_size, grade).reported() < 100


@pytest.mark.parametrize("grades", list(itertools.product((N, P, M), repeat=5)))
def test_a_grade_for_every_claim_gives_exactly_100(grades: tuple[Grade, ...]) -> None:
    result = _one_topic(5, *grades)
    assert (result.topics[0].chance, result.score, result.reported()) == (1, 100, 100)


def test_a_claim_not_answered_leaves_the_topic_open() -> None:
    assert _one_topic(5, M, M, M, M, "Not answered") == _one_topic(5, M, M, M, M)
    assert _one_topic(5, M, M, M, M, "Not answered").score == pytest.approx(100 * 6 / 7)


def test_a_claim_too_small_to_matter_need_not_be_asked() -> None:
    """The last of 15 claims moves the score by less than 7 points, whatever its grade."""
    assert _one_topic(15, *[M] * 14).reported() == 100


def test_the_score_is_the_average_by_weight_of_the_reached_topics() -> None:
    tree = _tree(_topic("A", 5, importance=3), _topic("B", 5), _topic("C", 5))
    grades: dict[str, Grade] = {f"A-c{n}": M for n in range(1, 6)} | {"B-c1": M, "B-c2": P}
    result = accuracy(topic_scores(tree, grades), UNIFORM)
    assert [topic.score.weight.topic.id for topic in result.topics] == ["A", "B"]
    assert result.score == pytest.approx(100 * (3 * 1 + 1 * 15 / 35) / 4)


def test_100_is_reported_only_when_every_topic_is_certain() -> None:
    tree = _tree(_topic("A", 5, importance=100), _topic("B", 5, importance=0.001))
    grades: dict[str, Grade] = {f"A-c{n}": M for n in range(1, 6)} | {"B-c1": M}
    result = accuracy(topic_scores(tree, grades))
    assert 99.995 < result.score < 100
    assert result.reported() == 99.99


def _with_prior(
    monkeypatch: pytest.MonkeyPatch, prior: GradePrior, pool_size: int, *grades: Grade
) -> Accuracy:
    monkeypatch.setitem(PRIORS, "test", {1: prior})
    given = {f"A-c{n}": grade for n, grade in enumerate(grades, start=1)}
    scores = topic_scores(_tree(_topic("A", pool_size)), given)
    return accuracy(scores, ScoringSnapshot(priors="test"))


def test_0_is_reported_only_for_a_true_0(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _with_prior(monkeypatch, GradePrior(not_met=20), 15, M)
    assert result.score == pytest.approx(0.0000156468, rel=1e-5)
    assert (result.reported(), result.reported(4), result.topics[0].reported()) == (
        0.01,
        1e-4,
        0.01,
    )
    # With a limit this small, no score of the whole pool is near enough to a sample of a third.
    none = _one_topic(5, M, N, N, delta=1)
    assert (none.score, none.reported(), none.topics[0].reported()) == (0, 0, 0)


def test_a_chance_stored_as_1_is_not_certainty(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _with_prior(monkeypatch, GradePrior(1e-18, 1e-18, 1), 5, M, M, M, M)
    assert result.topics[0].chance == 1
    assert (result.reported(), result.topics[0].reported()) == (99.99, 99.99)


def test_certainty_is_exactly_100_at_any_weight() -> None:
    """Without care for the order of the calculation, some of these give 99.99999999999999."""
    for tenths in range(1, 100):
        tree = _tree(_topic("A", 5, importance=tenths / 10), _topic("B", 5, importance=7))
        assert accuracy(topic_scores(tree, {f"A-c{n}": M for n in range(1, 6)})).score == 100


def test_the_snapshot_is_kept_and_its_priors_are_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PRIORS, "test", {1: GradePrior(met=5)})
    snapshot = ScoringSnapshot(priors="test")
    scores = topic_scores(_tree(_topic("A", 5)), {f"A-c{n}": M for n in range(1, 5)})
    result = accuracy(scores, snapshot)
    assert result.snapshot == snapshot
    assert result.score == pytest.approx(100 * 10 / 11)  # the last one: Met 9, others 1 each


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        ({"method": "jackknife"}, "method must be one of dirichlet-multinomial, not 'jackknife'"),
        ({"priors": "fitted"}, "priors must be one of uniform, v1, not 'fitted'"),
        ({"calibration": "v9"}, "calibration must be one of none, v1, not 'v9'"),
        ({"delta": 0}, "delta must be above 0 and at most 100, not 0"),
        ({"delta": 101}, "not 101"),
        ({"delta": math.nan}, "not nan"),
    ],
)
def test_a_snapshot_that_cannot_be_used_is_refused(setting: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ScoringSnapshot(**setting)


def test_score_refuses_a_pool_too_large_to_estimate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree_file, grades_file = tmp_path / "topics.json", tmp_path / "grades.json"
    tree_file.write_text(_tree(_topic("A", 16)).model_dump_json(), encoding="utf-8")
    grades_file.write_text('{"A-c1": "Met"}', encoding="utf-8")
    assert main(["score", str(tree_file), str(grades_file)]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "topics.json: topic A has 16 claims, and the most that can be estimated" in output.err
    log_file = tmp_path / "ai-interviewer-data" / "logs" / "interviewer.log"
    assert json.loads(log_file.read_text("utf-8").splitlines()[-1])["event"] == "tree.shape_error"
