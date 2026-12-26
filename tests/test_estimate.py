import itertools
import json
import logging
import math
import random
import time
from collections.abc import Sequence
from fractions import Fraction

import pytest

from interviewer.estimate import GradePrior, TopicEstimate, estimate_topics
from interviewer.score import Grade, topic_scores
from interviewer.tree import TopicTree, TreeError

HALF_POINTS: dict[Grade, int] = {"Not met": 0, "Partially met": 1, "Met": 2}
N, P, M = HALF_POINTS
SKEWED = GradePrior(0.5, 1.25, 3)


def _tree(*pool_sizes: int, subtopics: Sequence[int] = ()) -> TopicTree:
    """Main topics A, B, ... with these pools; A can have subtopics A.1, A.2, ..."""

    def topic(id_: str, pool_size: int) -> dict[str, object]:
        source = {"file": "a.md", "page": 1}
        claims = [
            {"id": f"{id_}-c{n}", "text": "It is so.", "source": source, "difficulty": "easy"}
            for n in range(1, pool_size + 1)
        ]
        return {"id": id_, "title": id_, "claims": claims, "subtopics": []}

    topics = [topic(letter, size) for letter, size in zip("ABC", pool_sizes, strict=False)]
    topics[0]["subtopics"] = [topic(f"A.{n}", size) for n, size in enumerate(subtopics, start=1)]
    return TopicTree.model_validate_json(json.dumps({"topics": topics}))


def _estimate(pool_size: int, grades: list[Grade], prior: GradePrior) -> TopicEstimate:
    given = {f"A-c{n}": grade for n, grade in enumerate(grades, start=1)}
    [estimate] = estimate_topics(topic_scores(_tree(pool_size), given), {1: prior})
    return estimate


def _by_brute_force(pool_size: int, grades: list[Grade], prior: GradePrior) -> list[Fraction]:
    """Every order in which the other claims could be graded, one claim after the other.

    Each grade is as likely as its share of the grades before it, the prior's included.
    """
    start = [Fraction(value) for value in (prior.not_met, prior.partially_met, prior.met)]
    for grade in grades:
        start[HALF_POINTS[grade]] += 1
    earned = sum(HALF_POINTS[grade] for grade in grades)
    chances = [Fraction(0)] * (2 * pool_size + 1)
    for others in itertools.product(range(3), repeat=pool_size - len(grades)):
        seen, chance = list(start), Fraction(1)
        for half_points in others:
            chance *= seen[half_points] / sum(seen)
            seen[half_points] += 1
        chances[earned + sum(others)] += chance
    return chances


@pytest.mark.parametrize("prior", [GradePrior(), SKEWED])
@pytest.mark.parametrize(
    ("pool_size", "grades"),
    [(5, [M]), (5, [P]), (5, [N, P]), (6, [M, P, N]), (7, [P, P]), (8, [M, M, N, P])],
)
def test_the_pool_score_agrees_with_brute_force(
    pool_size: int, grades: list[Grade], prior: GradePrior
) -> None:
    expected = [float(chance) for chance in _by_brute_force(pool_size, grades, prior)]
    chances = _estimate(pool_size, grades, prior).pool_chances
    assert chances == pytest.approx(expected, rel=1e-12, abs=0)


def test_one_answer_worked_out_by_hand() -> None:
    """One claim left after four Met: the next is Met with chance 5/7, the others 1/7 each."""
    chances = _estimate(5, [M, M, M, M], GradePrior()).pool_chances
    assert chances == pytest.approx([0] * 8 + [1 / 7, 1 / 7, 5 / 7])


@pytest.mark.parametrize(
    ("pool_size", "grades", "prior"),
    [(12, [M, P, P, N], GradePrior()), (15, [P], GradePrior()), (15, [M, P, M], SKEWED)],
)
def test_the_pool_score_agrees_with_simulation(
    pool_size: int, grades: list[Grade], prior: GradePrior
) -> None:
    """Draw how well the person knows the topic, then a grade for each claim not asked."""
    runs = 20_000
    rng = random.Random(11)
    alphas = [prior.not_met, prior.partially_met, prior.met]
    for grade in grades:
        alphas[HALF_POINTS[grade]] += 1
    earned = sum(HALF_POINTS[grade] for grade in grades)
    seen = [0] * (2 * pool_size + 1)
    for _ in range(runs):
        # Gamma draws in proportion are a Dirichlet draw; choices() needs no total of 1.
        knows = [rng.gammavariate(alpha, 1) for alpha in alphas]
        seen[earned + sum(rng.choices(range(3), knows, k=pool_size - len(grades)))] += 1
    chances = _estimate(pool_size, grades, prior).pool_chances
    for count, chance in zip(seen, chances, strict=True):
        # Within 5 standard errors, and one run of slack where the chance is almost 0.
        slack = 5 * math.sqrt(chance * (1 - chance) / runs) + 1 / runs
        assert count / runs == pytest.approx(chance, abs=slack)


def test_a_pool_asked_in_full_has_one_possible_score() -> None:
    estimate = _estimate(5, [M, M, P, N, M], GradePrior())
    assert estimate.pool_chances == tuple(float(h == 7) for h in range(11))
    assert estimate.score.score == 7 / 10


def test_a_claim_not_answered_is_predicted_like_one_not_asked() -> None:
    answered = _estimate(5, [M, P], GradePrior())
    assert _estimate(5, [M, P, "Not answered"], GradePrior()).pool_chances == answered.pool_chances
    assert answered.score.counts == (0, 1, 1)


def test_only_reached_topics_are_estimated_each_from_its_own_answers() -> None:
    tree = _tree(5, 6, 7)
    grades: dict[str, Grade] = {"A-c1": M, "B-c1": "Not answered", "C-c1": N}
    estimates = estimate_topics(topic_scores(tree, grades))
    assert [estimate.score.weight.topic.id for estimate in estimates] == ["A", "C"]
    assert estimates[0].pool_chances == _estimate(5, [M], GradePrior()).pool_chances
    assert estimates[1].pool_chances == _estimate(7, [N], GradePrior()).pool_chances


def test_each_level_has_its_own_prior_and_the_uniform_one_until_it_is_fitted() -> None:
    scores = topic_scores(_tree(5, subtopics=[5]), {"A-c1": P, "A.1-c1": P})
    top, below = estimate_topics(scores, {2: SKEWED})
    assert top.pool_chances == _estimate(5, [P], GradePrior()).pool_chances
    assert below.pool_chances == _estimate(5, [P], SKEWED).pool_chances


@pytest.mark.parametrize("value", [0, -1, math.nan, math.inf, 1_000_001])
def test_a_prior_that_cannot_be_used_is_refused(value: float) -> None:
    with pytest.raises(ValueError, match="a prior must be above 0 and at most 1000000, not"):
        GradePrior(met=value)


def test_the_smallest_prior_is_not_lost_to_rounding() -> None:
    tiny = GradePrior(not_met=1e-18)
    expected = [float(chance) for chance in _by_brute_force(5, [M, M, M, M], tiny)]
    assert expected[8] == pytest.approx(1e-18 / 6)
    chances = _estimate(5, [M, M, M, M], tiny).pool_chances
    assert chances == pytest.approx(expected, rel=1e-12, abs=0)


def test_a_pool_above_the_shape_rule_is_refused_reached_or_not() -> None:
    """70 claims with the largest prior would overflow. ``topic_scores`` allows any pool size."""
    scores = topic_scores(_tree(5, 70), {"A-c1": M})
    with pytest.raises(TreeError, match="topic B has 70 claims, and the most that can be est"):
        estimate_topics(scores)


def test_the_largest_prior_still_gives_chances_that_add_to_1() -> None:
    largest = GradePrior(1_000_000, 1_000_000, 1_000_000)
    assert math.fsum(_estimate(15, [M], largest).pool_chances) == pytest.approx(1)


def test_an_update_of_400_topics_takes_well_under_a_second(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-18, with the largest pools and one answer each: the most there is to work out."""
    tree = _tree(15, subtopics=[15] * 399)
    scores = topic_scores(tree, {f"{topic.id}-c1": M for _, topic in tree.walk()})
    start = time.perf_counter()
    with caplog.at_level(logging.INFO, logger="interviewer"):
        estimates = estimate_topics(scores)
    assert time.perf_counter() - start < 0.5
    assert len(estimates) == 400
    [record] = caplog.records
    fields = vars(record)["fields"]
    assert (record.getMessage(), fields["topics"]) == ("estimate.update", 400)
    assert 0 < fields["seconds"] < 0.5
