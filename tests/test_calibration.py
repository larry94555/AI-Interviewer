import hashlib
import json
import random
from dataclasses import asdict, replace
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

from interviewer.accuracy import (
    CALIBRATIONS,
    DEFAULT_SNAPSHOT,
    METHOD,
    ScoringSnapshot,
    accuracy,
    calibrated_sample_chance,
    latest_calibration,
    sample_chance,
)
from interviewer.calibration import Calibration, Step, corrected
from interviewer.calibration_fit import fit_steps
from interviewer.cli import main
from interviewer.harness import run_batch
from interviewer.metrics import GroupedMetrics, average_gap
from interviewer.score import SCORING_RULE, Grade, topic_scores
from interviewer.simulate import PROFILES
from interviewer.tree import TopicTree

NOT_CALIBRATED = ScoringSnapshot()


def _topics(chance: float, right: int, wrong: int) -> list[tuple[float, bool]]:
    return [(chance, True)] * right + [(chance, False)] * wrong


def _shares(*counts: tuple[int, int]) -> list[float]:
    """What the steps should hold, for the topics right and all topics of each."""
    return [(right + 1) / (topics + 2) for right, topics in counts]


def test_each_chance_becomes_how_often_it_was_right() -> None:
    steps = fit_steps(_topics(0.2, 40, 60) + _topics(0.5, 90, 60) + _topics(0.9, 190, 10))
    assert [step.start for step in steps] == pytest.approx([0, 0.35, 0.7])
    assert [step.chance for step in steps] == _shares((40, 100), (90, 150), (190, 200))


def test_a_higher_chance_is_never_corrected_to_a_lower_one() -> None:
    """0.5 was right less often than 0.4, and together they were less often than 0.3."""
    chances = _topics(0.3, 60, 40) + _topics(0.4, 65, 35) + _topics(0.5, 40, 60)
    steps = fit_steps(chances + _topics(0.8, 90, 10))
    assert [step.start for step in steps] == pytest.approx([0, 0.65])
    assert [step.chance for step in steps] == _shares((60 + 65 + 40, 300), (90, 100))


def test_the_steps_rise_and_follow_how_often_the_chances_were_right() -> None:
    rng = random.Random(1)
    chances = [(chance, rng.random() < chance**2) for chance in (rng.random() for _ in range(9999))]
    steps = fit_steps(chances)
    assert len(steps) > 10
    assert steps == sorted(steps, key=lambda step: step.start)
    assert all(a.chance < b.chance for a, b in zip(steps, steps[1:], strict=False))
    for chance in (0.1, 0.5, 0.9):
        assert corrected(chance, steps) == pytest.approx(chance**2, abs=0.05)


def test_chances_with_few_topics_are_taken_together() -> None:
    steps = fit_steps(_topics(0.1, 0, 60) + _topics(0.2, 30, 30) + _topics(0.6, 150, 50))
    assert [step.chance for step in steps] == _shares((30, 120), (150, 200))
    # Those left at the end go with the ones before them.
    steps = fit_steps(_topics(0.2, 30, 70) + _topics(0.6, 99, 0))
    assert steps == [Step(0, _shares((129, 199))[0])]


def test_no_number_of_topics_gives_certainty() -> None:
    steps = fit_steps(_topics(0.1, 0, 25_000) + _topics(0.9, 25_000, 0))
    assert 0 < steps[0].chance < steps[1].chance < 1


def test_chances_close_together_keep_their_own_steps() -> None:
    close = (0.33895389, 0.33896236, 0.33896237)
    groups = [
        _topics(chance, right, 100 - right)
        for chance, right in zip(close, (20, 50, 80), strict=True)
    ]
    steps = fit_steps(groups[0] + groups[1] + groups[2])
    expected = _shares((20, 100), (50, 100), (80, 100))
    assert [corrected(chance, steps) for chance in close] == expected


def test_a_step_reaches_up_to_the_start_of_the_next() -> None:
    steps = (Step(0, 0.2), Step(0.5, 0.6), Step(0.9, 0.8))
    chances = (0, 0.4999, 0.5, 0.8999, 0.9, 1)
    assert [corrected(chance, steps) for chance in chances] == [0.2, 0.2, 0.6, 0.6, 0.8, 0.8]


def _tree(*ids: str) -> TopicTree:
    """Topics of 5 claims that count the same."""
    claim = {"text": "It is so.", "source": {"file": "a.md", "page": 1}, "difficulty": "easy"}
    topics = [
        {
            "id": id_,
            "title": id_,
            "importance": 1,
            "claims": [claim | {"id": f"{id_}-c{n}"} for n in range(1, 6)],
        }
        for id_ in ids
    ]
    return TopicTree.model_validate_json(json.dumps({"topics": topics}))


def test_the_accuracy_score_uses_the_corrected_chances(monkeypatch: pytest.MonkeyPatch) -> None:
    plain = NOT_CALIBRATED
    settings = (plain.rule, plain.method, plain.priors, plain.delta)
    calibration = Calibration(*settings, steps=(Step(0, 0.25), Step(0.9999, 0.5)))
    monkeypatch.setitem(CALIBRATIONS, "test", calibration)
    snapshot = ScoringSnapshot(calibration="test")
    grades: dict[str, Grade] = {f"A-c{n}": "Met" for n in range(1, 6)}
    grades["B-c1"] = "Met"
    result = accuracy(topic_scores(_tree("A", "B", "C"), grades), snapshot)
    # A is certain, which no calibration changes. C was not reached.
    assert [topic.chance for topic in result.topics] == [1, 0.25]
    assert result.score == pytest.approx(62.5)
    assert calibrated_sample_chance((0, 0, 5), 5, 1, snapshot) == 1
    assert calibrated_sample_chance((0, 0, 1), 5, 1, snapshot) == 0.25
    assert calibrated_sample_chance((0, 0, 0), 5, 1, snapshot) == 0
    assert sample_chance((0, 0, 1), 5, 1, snapshot) == sample_chance(
        (0, 0, 1), 5, 1, NOT_CALIBRATED
    )


def test_a_calibration_is_only_used_with_the_settings_it_was_fitted_for() -> None:
    assert DEFAULT_SNAPSHOT.calibration == latest_calibration("v2") == list(CALIBRATIONS)[-1]
    assert latest_calibration("uniform") == "none"
    for other in ({"priors": "uniform"}, {"delta": 5}):
        settings: dict[str, Any] = {"calibration": "v2"} | other
        with pytest.raises(ValueError, match="calibration v2 is only for .*, priors v2"):
            ScoringSnapshot(**settings)


def test_a_calibration_from_before_the_scoring_rule_changed_is_never_used() -> None:
    assert CALIBRATIONS["v1"].rule == "skipped-is-left-out"
    assert latest_calibration("v1") == "none"
    with pytest.raises(ValueError, match="calibration v1 is only for scoring rule skipped-is-left"):
        ScoringSnapshot(priors="v1", calibration="v1")


def test_a_version_never_changes() -> None:
    """Scores that name it must be the same when they are worked out again."""
    for name, steps in (("v1", STEPS_V1), ("v2", STEPS_V2)):
        version = CALIBRATIONS[name]
        assert (version.method, version.priors, version.delta) == (METHOD, name, 10)
        assert [(step.start, step.chance) for step in version.steps] == steps


STEPS_V1 = [
    (0.0, 0.43601895734597157),
    (0.336827004, 0.5951118963486455),
    (0.5977268235, 0.6094117647058823),
    (0.664087609, 0.6153846153846154),
    (0.7267414624999999, 0.693069306930693),
    (0.7624248840000001, 0.7718446601941747),
    (0.7974017314999999, 0.7735849056603774),
    (0.808858526, 0.7941176470588235),
    (0.8275822405, 0.8110749185667753),
    (0.8638329595, 0.8904899135446686),
    (0.9013772265, 0.8987341772151899),
    (0.9063912869999999, 0.9435483870967742),
    (0.9100244854999999, 0.9439426969791342),
    (0.965241503, 0.970873786407767),
]

STEPS_V2 = [
    (0.0, 0.5672514619883041),
    (0.3089542455, 0.652190332326284),
    (0.5738305745000001, 0.7062706270627063),
    (0.633702079, 0.7264957264957265),
    (0.661287842, 0.75),
    (0.6784576735, 0.7970297029702971),
    (0.7316887944999999, 0.8333333333333334),
    (0.7495655459999999, 0.8557692307692307),
    (0.7735773115, 0.8558558558558559),
    (0.8109429095, 0.8578199052132701),
    (0.8427820425000001, 0.8754098360655738),
    (0.8886344545, 0.8943661971830986),
    (0.9000519745, 0.9360709286047597),
    (0.925940529, 0.9413377192982456),
    (0.9619441915, 0.9439252336448598),
    (0.9665747665, 0.9629629629629629),
]


def test_on_held_out_runs_the_corrected_chances_are_closer() -> None:
    """With other trees and candidates than those of the fit, which had seed 1."""
    metrics = GroupedMetrics()
    for profile in PROFILES:
        metrics.add(run_batch("adaptive", profile, 20, 30, 3))
    together = metrics.groups()[-1]
    calibrated, before = average_gap(together.bands), average_gap(together.uncalibrated_bands)
    assert calibrated is not None and before is not None
    assert calibrated < before


def test_the_calibration_changes_the_questions_of_the_adaptive_policy_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """That policy leaves a topic when the chance shown has reached its target."""
    # The steps of v1, because with those of v2 the same chances reach the target as without.
    steps = replace(CALIBRATIONS["v1"], rule=SCORING_RULE)
    monkeypatch.setitem(CALIBRATIONS, "steps of v1", steps)
    calibrated = ScoringSnapshot(priors="v1", calibration="steps of v1")
    for policy, same_questions in (("adaptive", False), ("goal_default", True)):
        before, after = (
            list(run_batch(policy, "core_only", 10, 30, 1, snapshot))
            for snapshot in (ScoringSnapshot(priors="v1"), calibrated)
        )
        assert all(a.accuracy != b.accuracy for a, b in zip(before, after, strict=True))
        counts = [[[t.counts for t in run.topics] for run in runs] for runs in (before, after)]
        assert (counts[0] == counts[1]) == same_questions


def _topic(**changes: Any) -> dict[str, Any]:
    return {"level": 1, "counts": [0, 0, 1], "pool_counts": [0, 0, 5], "certain": False} | changes


def _row(topics: list[dict[str, Any]], **changes: Any) -> str:
    row = {
        "split": "training",
        "policy": "adaptive",
        "profile": "random",
        "batch_runs": 10,
        "batch_seed": 7,
        "questions": 20,
        "snapshot": asdict(DEFAULT_SNAPSHOT),
        "topics": topics,
    }
    return json.dumps(row | changes) + "\n"


def _results(home: Path, text: str) -> Path:
    file = home / "ai-interviewer-data" / "harness" / "results.jsonl"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")
    return file


def test_calibrate_uses_the_training_runs_of_adaptive_and_saves_what_a_version_needs(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wrong = _topic(pool_counts=[4, 0, 1])
    certain = _topic(counts=[1, 0, 4], pool_counts=[1, 0, 4], certain=True)
    text = _row([_topic()] * 600 + [wrong] * 400 + [certain] * 50)
    text += _row([wrong] * 500, policy="goal_default") + _row([wrong] * 500, split="held_out")
    results = _results(isolated_home, text)
    assert main(["harness", "calibrate"]) == 0
    output = capsys.readouterr().out
    assert "Fitted on 1000 topics of 1 training interviews\nPolicy: adaptive\n" in output
    source = "--runs 10 --questions 20 --seed 7 --priors v2 --calibration v2"
    assert f"From harness run {source}\n" in output
    assert "from  0.00      59.98\n" in output
    assert f"The app still uses calibration {DEFAULT_SNAPSHOT.calibration}" in output
    saved = json.loads(results.with_name("calibration.json").read_text("utf-8"))
    # The chance is worked out from the grades, so results that were calibrated can be used.
    assert saved["steps"] == [{"start": 0, "chance": 601 / 1002}]
    assert saved["results_sha256"] == hashlib.sha256(results.read_bytes()).hexdigest()
    version = files("interviewer") / "accuracy_calibration" / "accuracy_calibration_v1.json"
    assert saved.keys() == json.loads(version.read_text("utf-8")).keys()
    log = isolated_home / "ai-interviewer-data" / "logs" / "interviewer.log"
    events = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    loaded = next(event for event in events if event["event"] == "calibration.loaded")
    assert loaded["latest"] == DEFAULT_SNAPSHOT.calibration
    last = events[-1]
    assert (last["event"], last["topics"], last["steps"]) == ("calibration.fit.end", 1000, 1)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (None, "run interviewer harness run first"),
        ("", "is empty"),
        (_row([_topic()] * 999), "only 999 topics"),
        (_row([_topic()] * 1000, policy="goal_default"), "only 0 topics"),
        (_row([_topic(counts=[0, 0, 5], certain=True)] * 1000), "only 0 topics"),
        *(
            (_row([_topic()] * 1000 + [_topic(**wrong)]), "does not hold the results")
            for wrong in (
                {"certain": 0},
                {"certain": None},
                {"certain": True},  # the 4 open claims could still move it
                {"counts": [0, 0, 5]},  # nothing is open, so it is certain
                {"pool_counts": [0, 0, 0]},
                {"pool_counts": [5, 0, 0]},  # without the grade that was asked
                {"pool_counts": [0, 0, 16]},
                {"pool_counts": None},
            )
        ),
    ],
)
def test_results_that_cannot_be_fitted_keep_the_earlier_fit(
    text: str | None, message: str, isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = _results(isolated_home, text or "").with_name("calibration.json")
    if text is None:
        file.with_name("results.jsonl").unlink()
    file.write_text("earlier")
    assert main(["harness", "calibrate"]) == 1
    assert message in capsys.readouterr().err
    assert file.read_text() == "earlier"


def test_run_takes_a_calibration_that_fits_the_priors(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    command = ["harness", "run", "--policy", "adaptive", "--profile", "random", "--runs", "1"]
    file = isolated_home / "ai-interviewer-data" / "harness" / "results.jsonl"
    for options, used in (
        ([], "v2"),
        (["--calibration", "none"], "none"),
        (["--priors", "uniform"], "none"),
        (["--priors", "v1"], "none"),
    ):
        assert main([*command, *options]) == 0
        assert json.loads(file.read_text("utf-8"))["snapshot"]["calibration"] == used
    capsys.readouterr()
    assert main([*command, "--priors", "uniform", "--calibration", "v2"]) == 1
    assert "calibration v2 is only for" in capsys.readouterr().err
    assert main([*command, "--priors", "v1", "--calibration", "v1"]) == 1
    assert "calibration v1 is only for scoring rule" in capsys.readouterr().err
