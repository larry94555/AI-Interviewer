import json
from collections import Counter
from pathlib import Path

import pytest

from interviewer.cli import main
from interviewer.score import Grade, mastery_score, topic_scores
from interviewer.simulate import GRADER_NOISE, OUTCOMES, PROFILES, Mix, simulate
from interviewer.tree import TopicTree, synthetic_tree, topic_weights

TREE = synthetic_tree(2, levels=2)
NO_NOISE: dict[Grade, Mix] = {
    "Not met": (1, 0, 0),
    "Partially met": (0, 1, 0),
    "Met": (0, 0, 1),
}


def _claims(tree: TopicTree) -> list[str]:
    return [claim.id for _, topic in tree.walk() for claim in topic.claims]


def _known_topics(profile: str, seed: int = 1) -> set[str]:
    """The topics whose claims are all Met. Every other topic must be all Not met."""
    (candidate,) = simulate(TREE, profile, 1, seed)
    known = set()
    for _, topic in TREE.walk():
        (outcome,) = {candidate.truth[claim.id] for claim in topic.claims}
        assert outcome in ("Met", "Not met")
        if outcome == "Met":
            known.add(topic.id)
    return known


def _outcomes(profile: str, runs: int = 200) -> dict[Grade, float]:
    """How often each true outcome comes up."""
    counts = Counter(
        outcome for c in simulate(TREE, profile, runs, 1) for outcome in c.truth.values()
    )
    return {outcome: counts[outcome] / counts.total() for outcome in OUTCOMES}


@pytest.mark.parametrize("profile", PROFILES)
def test_every_claim_has_a_true_outcome_and_a_grade(profile: str) -> None:
    for candidate in simulate(TREE, profile, 5, 1):
        assert list(candidate.truth) == list(candidate.grades) == _claims(TREE)
        assert list(candidate.full_grades) == _claims(TREE)
        assert set(candidate.truth.values()) <= set(OUTCOMES)
        assert set(candidate.full_grades.values()) <= set(OUTCOMES)


def test_core_only_knows_level_1_and_details_without_core_knows_the_rest() -> None:
    core = {topic.id for topic in TREE.topics}
    everything = {topic.id for _, topic in TREE.walk()}
    assert _known_topics("core_only") == core
    assert _known_topics("details_without_core") == everything - core != set()


def test_core_only_true_mastery_is_the_weight_of_level_1() -> None:
    (candidate,) = simulate(TREE, "core_only", 1, 1)
    core = sum(weight.points for weight in topic_weights(TREE) if weight.level == 1)
    assert mastery_score(topic_scores(TREE, candidate.truth)) == pytest.approx(core)


def test_one_branch_deep_knows_one_whole_branch_that_differs_by_candidate() -> None:
    branches = set()
    for seed in range(30):
        known = _known_topics("one_branch_deep", seed)
        (letter,) = {id_[0] for id_ in known}
        assert known == {topic.id for _, topic in TREE.walk() if topic.id[0] == letter}
        branches.add(letter)
    assert branches == {topic.id for topic in TREE.topics}


@pytest.mark.parametrize(
    ("profile", "expected"),
    [
        ("uniform_partial", (0.25, 0.5, 0.25)),
        ("evasive", (0.25, 0.5, 0.25)),
        ("misconception_prone", (0.4, 0, 0.6)),
        ("random", (1 / 3, 1 / 3, 1 / 3)),
    ],
)
def test_mixed_profiles_have_their_share_of_each_outcome(
    profile: str, expected: tuple[float, ...]
) -> None:
    assert list(_outcomes(profile).values()) == pytest.approx(expected, abs=0.03)


def test_random_knows_topics_to_different_degrees_and_uniform_partial_does_not() -> None:
    def spread(profile: str) -> float:
        """How far a topic's score is from 0.5, on average."""
        gaps = [
            abs(topic.score - 0.5)
            for candidate in simulate(TREE, profile, 100, 1)
            for topic in topic_scores(TREE, candidate.truth)
        ]
        return sum(gaps) / len(gaps)

    assert spread("random") > 1.5 * spread("uniform_partial")


@pytest.mark.parametrize("truth", OUTCOMES)
def test_the_grader_errs_as_often_as_the_noise_says(truth: Grade) -> None:
    given = Counter(
        grade
        for candidate in simulate(TREE, "uniform_partial", 300, 1)
        for claim, grade in candidate.full_grades.items()
        if candidate.truth[claim] == truth
    )
    shares = [given[grade] / given.total() for grade in OUTCOMES]
    assert shares == pytest.approx(GRADER_NOISE[truth], abs=0.01)


def test_without_noise_the_grades_are_the_truth() -> None:
    for candidate in simulate(TREE, "random", 20, 1, NO_NOISE):
        assert candidate.grades == candidate.full_grades == candidate.truth


@pytest.mark.parametrize("noise", [GRADER_NOISE, NO_NOISE])
@pytest.mark.parametrize("profile", PROFILES)
def test_a_skipped_claim_keeps_the_grade_an_answer_would_get(
    profile: str, noise: dict[Grade, Mix]
) -> None:
    for candidate in simulate(TREE, profile, 50, 1, noise):
        for claim, grade in candidate.grades.items():
            if grade != "Not answered":
                assert grade == candidate.full_grades[claim]
            if noise is NO_NOISE:
                assert candidate.full_grades[claim] == candidate.truth[claim]


def test_only_the_evasive_leave_claims_unanswered_and_never_a_known_one() -> None:
    unanswered: Counter[Grade] = Counter()
    unsure = 0
    for profile in PROFILES:
        for candidate in simulate(TREE, profile, 100, 1):
            for claim, grade in candidate.grades.items():
                if grade == "Not answered":
                    assert profile == "evasive"
                    unanswered[candidate.truth[claim]] += 1
                unsure += profile == "evasive" and candidate.truth[claim] != "Met"
    assert unanswered["Met"] == 0
    assert unanswered.total() / unsure == pytest.approx(0.7, abs=0.02)


def test_the_same_seed_gives_the_same_candidates_however_many_runs() -> None:
    five = list(simulate(TREE, "random", 5, 1))
    assert five == list(simulate(TREE, "random", 9, 1))[:5]
    assert five[0] != five[1]
    assert five != list(simulate(TREE, "random", 5, 2))


def test_asking_gives_only_the_grades_asked_for() -> None:
    (candidate,) = simulate(TREE, "random", 1, 1)
    assert candidate.ask("A-c2", "A-c1") == {
        "A-c2": candidate.grades["A-c2"],
        "A-c1": candidate.grades["A-c1"],
    }


def test_simulate_prints_the_true_mastery_and_logs_the_run(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["harness", "simulate", "--profile", "core_only", "--runs", "3"]) == 0
    output = capsys.readouterr().out
    assert "Profile: core_only, knows every main topic and nothing below them" in output
    assert "Made up tree: 93 topics, 3 levels, 945 claims" in output
    assert "True mastery                62.00   62.00    62.00" in output
    assert "Not answered: 0.0% of the claims" in output
    log_file = isolated_home / "ai-interviewer-data" / "logs" / "interviewer.log"
    start, end = (json.loads(line) for line in log_file.read_text("utf-8").splitlines()[-2:])
    assert (start["event"], start["profile"], start["runs"]) == ("sim.run.start", "core_only", 3)
    assert (end["event"], end["true_mastery"]) == ("sim.run.end", 62)
    assert end["seconds"] >= 0


@pytest.mark.parametrize("runs", ["0", "-1", "ten", "1.5"])
def test_simulate_refuses_a_wrong_number_of_runs(
    runs: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        main(["harness", "simulate", "--profile", "core_only", "--runs", runs])
    assert "must be a whole number above 0" in capsys.readouterr().err
