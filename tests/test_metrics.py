from statistics import fmean
from typing import Any

import pytest

from interviewer.accuracy import DEFAULT_SNAPSHOT, _chance
from interviewer.estimate import GradePrior, pool_chances
from interviewer.estimate_check import EstimateCheck
from interviewer.harness import RunResult, TopicResult, run_batch
from interviewer.metrics import (
    ALL_PROFILES,
    Band,
    EstimateMetrics,
    GroupedMetrics,
    Metrics,
    average_gap,
)
from interviewer.time_estimate import QuestionsEstimate

Counts = tuple[int, int, int]


def _topic(
    accuracy: float,
    counts: Counts = (0, 0, 1),
    pool: Counts = (0, 0, 10),
    certain: bool = False,
) -> TopicResult:
    return TopicResult(
        topic="A",
        level=1,
        points=100,
        counts=counts,
        pool_counts=pool,
        score=0,
        pool_score=0,
        accuracy=accuracy,
        certain=certain,
    )


def _run(mastery: float = 50, topics: tuple[TopicResult, ...] = (), **changes: Any) -> RunResult:
    values: dict[str, Any] = {
        "policy": "adaptive",
        "profile": "random",
        "run": 8,
        "batch_runs": 10,
        "batch_seed": 1,
        "split": "held_out",
        "seed": 1,
        "tree_topics": 10,
        "questions": 30,
        "asked": 30,
        "questions_to_target": None,
        "mastery": mastery,
        "sampling_reference": 50,
        "answered_reference": 60,
        "true_mastery": 50,
        "accuracy": 50,
        "snapshot": DEFAULT_SNAPSHOT,
        "topics": topics,
        "estimate_checks": (),
    }
    return RunResult(**(values | changes))


def _groups(*results: RunResult) -> list[Metrics]:
    metrics = GroupedMetrics()
    metrics.add(results)
    return metrics.groups()


def test_bias_has_a_sign_and_error_does_not() -> None:
    (group,) = _groups(_run(40), _run(56), _run(52))
    assert group.bias == pytest.approx(-2 / 3)
    assert group.error == pytest.approx(6)
    assert group.answered_bias == pytest.approx(-2 / 3 - 10)
    assert group.interviews == 3


@pytest.mark.parametrize(
    ("mastery", "bias_good", "error_good"),
    [(55, True, True), (45, True, True), (55.1, False, True), (44.9, False, True)]
    + [(58, False, True), (58.1, False, False), (41.9, False, False)],
)
def test_the_mastery_targets_include_their_limits(
    mastery: float, bias_good: bool, error_good: bool
) -> None:
    (group,) = _groups(_run(mastery))
    assert (group.bias_meets_target, group.error_meets_target) == (bias_good, error_good)


def test_training_runs_do_not_count() -> None:
    (group,) = _groups(_run(52), _run(90, split="training"))
    assert (group.interviews, group.bias) == (1, 2)
    assert _groups(_run(split="training")) == []


def test_each_policy_has_its_profiles_and_then_all_of_them_together() -> None:
    groups = _groups(
        _run(52, profile="random"),
        _run(60, profile="evasive"),
        _run(70, profile="random", policy="goal_default"),
    )
    assert [(group.policy, group.profile, group.bias) for group in groups] == [
        ("adaptive", "random", 2),
        ("adaptive", "evasive", 10),
        ("adaptive", ALL_PROFILES, 6),
        ("goal_default", "random", 20),
    ]


@pytest.mark.parametrize(
    ("needed", "median", "reached"),
    [([10, 20, 30], 20, 3), ([10, 20, None, None], 20, 2), ([10, None, None], None, 1)],
)
def test_an_interview_that_never_reached_the_target_counts_as_the_slowest(
    needed: list[int | None], median: int | None, reached: int
) -> None:
    (group,) = _groups(*(_run(questions_to_target=questions) for questions in needed))
    assert (group.questions_to_target, group.reached_target) == (median, reached)


def test_a_band_compares_the_chances_stated_with_how_often_they_were_right() -> None:
    right = (0, 0, 9)  # the claim asked was Met, and so is the whole pool
    exactly_10_off = (1, 0, 9)
    wrong = (1, 1, 8)
    (group,) = _groups(
        _run(topics=(_topic(70, pool=right), _topic(79.9, pool=wrong))),
        _run(topics=(_topic(72, pool=exactly_10_off), _topic(80, pool=wrong))),
    )
    assert [band.topics for band in group.bands] == [3, 1]
    assert group.bands[0].stated == pytest.approx((70 + 79.9 + 72) / 3)
    assert group.bands[0].observed == pytest.approx(200 / 3)
    assert (group.bands[1].stated, group.bands[1].observed) == (80, 0)


def test_the_uniform_bands_are_about_the_same_topics() -> None:
    wrong = _topic(75, pool=(2, 0, 3))
    (group,) = _groups(_run(topics=(wrong, _topic(75, pool=(0, 1, 4)), _topic(100, certain=True))))
    assert group.bands == (Band(topics=2, stated=75, observed=50),)
    (uniform,) = group.uniform_bands
    assert (uniform.topics, uniform.observed) == (2, 50)
    # After one Met, the 4 other claims may lose at most 1 of their 8 half points: all Met is 5 of
    # the 35 weighted ways, and one Partially met is 4.
    assert uniform.stated == pytest.approx(100 * 9 / 35)
    assert average_gap(group.bands) == 25
    assert average_gap(()) is None


def test_topics_that_were_certain_are_counted_apart() -> None:
    (group,) = _groups(_run(topics=(_topic(100, certain=True), _topic(99.9))))
    assert group.certain_topics == 1
    assert [band.topics for band in group.bands] == [1]


def test_a_chance_stored_as_100_can_still_be_wrong() -> None:
    asked = (0, 0, 13)
    prior = GradePrior(0.000001, 0.000001, 1_000_000)
    chance, certain = _chance(asked, pool_chances(asked, prior, 15), delta=10)
    assert (chance, certain) == (1, False)
    topic = _topic(100 * chance, asked, pool=(2, 0, 13), certain=certain)
    (group,) = _groups(_run(topics=(topic, _topic(95))))
    assert group.certain_topics == 0
    assert [(band.topics, band.observed) for band in group.bands] == [(2, 50)]


def test_bands_not_judged_leave_the_target_open_unless_another_misses() -> None:
    good = (_topic(95),) * 100
    missed = (_topic(15),) * 100  # all of them right
    (all_good,) = _groups(_run(topics=good))
    (one_left,) = _groups(_run(topics=good + missed[:99]))
    (one_missed,) = _groups(_run(topics=good[:99] + missed))
    (none,) = _groups(_run())
    outcomes = [group.bands_meet_target for group in (all_good, one_left, one_missed, none)]
    assert outcomes == [True, None, False, None]


def test_a_band_is_judged_only_with_enough_topics() -> None:
    (few,) = _groups(_run(topics=(_topic(95),) * 99))
    (enough,) = _groups(_run(topics=(_topic(95),) * 100))
    assert (few.judged_bands, enough.judged_bands) == ((), enough.bands)


@pytest.mark.parametrize(
    ("observed", "good"), [(60, True), (80, True), (59.9, False), (80.1, False)]
)
def test_a_band_may_be_10_points_off(observed: float, good: bool) -> None:
    assert Band(topics=100, stated=70, observed=observed).meets_target == good


def test_the_metrics_of_real_runs_match_their_results() -> None:
    results = list(run_batch("adaptive", "random", 20, 30, 1))
    held_out = [result for result in results if result.split == "held_out"]
    (group,) = _groups(*results)
    topics = [topic for result in held_out for topic in result.topics]
    assert group.interviews == len(held_out) == 6
    assert group.certain_topics + sum(band.topics for band in group.bands) == len(topics)
    right = [abs(topic.score - topic.pool_score) <= 10 + 1e-9 for topic in topics]
    observed = sum(band.topics * band.observed / 100 for band in group.bands)
    assert observed + group.certain_topics == pytest.approx(sum(right))


Made = tuple[int, int | None, int | None, int, int | None]


def _checked(*checks: Made) -> RunResult:
    """Each: after how many questions, the number needed, and the estimate with its range."""
    return _run(
        estimate_checks=tuple(
            EstimateCheck(asked, QuestionsEstimate(*estimate), needed)
            for asked, needed, *estimate in checks
        )
    )


def test_estimates_are_compared_with_what_was_needed_after_the_same_questions() -> None:
    (group,) = _groups(
        _checked((0, 20, 26, 20, 30), (10, 20, 21, 18, 25)),
        _checked((0, 9, 26, 20, 30), (10, 31, 29, 25, 35)),  # there after 9, then below it again
        _checked((0, 31, 26, 20, 30)),  # at the target at the second checkpoint
        _run(),  # not checked
    )
    assert group.estimates == (
        EstimateMetrics(0, 3, needed=20, estimated=26, error=6, in_range=100 * fmean([1, 0, 0])),
        EstimateMetrics(10, 2, needed=20, estimated=21, error=1, in_range=100),
    )


def test_never_can_be_estimated_right_or_wrong() -> None:
    right = _checked((0, None, None, 40, None))
    wrong = _checked((0, None, 26, 20, 30))
    (group,) = _groups(right, right, wrong)
    assert group.estimates == (
        EstimateMetrics(0, 3, None, None, error=0, in_range=100 * fmean([1, 1, 0])),
    )
    (group,) = _groups(right, wrong, wrong)
    assert (group.estimates[0].estimated, group.estimates[0].error) == (26, None)


def test_without_checked_estimates_there_is_nothing_to_compare() -> None:
    (group,) = _groups(_run())
    assert group.estimates == ()
