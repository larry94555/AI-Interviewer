import hashlib
import json
import math
import random
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

from interviewer.accuracy import LATEST_PRIORS, PRIORS, ScoringSnapshot
from interviewer.cli import main
from interviewer.estimate import GradePrior
from interviewer.harness import run_batch
from interviewer.harness_results import Counts
from interviewer.metrics import GroupedMetrics, average_gap
from interviewer.prior_fit import MIN_PRIOR, CannotFit, fit_prior
from interviewer.simulate import PROFILES

UNIFORM = asdict(ScoringSnapshot(priors="uniform"))


def _made_up(prior: tuple[float, float, float], topics: int) -> list[Counts]:
    """Topics that truly follow this prior, with 1 to 15 answers each."""
    rng = random.Random(1)
    made: list[Counts] = []
    for _ in range(topics):
        mix = [rng.gammavariate(value, 1) for value in prior]
        grades = rng.choices(range(3), mix, k=rng.randint(1, 15))
        made.append((grades.count(0), grades.count(1), grades.count(2)))
    return made


def _likelihood(topics: list[Counts], prior: list[float]) -> float:
    """The logarithm of the Dirichlet multinomial, without the part no prior changes."""
    total = 0.0
    for counts in topics:
        total += math.lgamma(sum(prior)) - math.lgamma(sum(prior) + sum(counts))
        for value, count in zip(prior, counts, strict=True):
            total += math.lgamma(value + count) - math.lgamma(value)
    return total


@pytest.mark.parametrize("true", [(1, 1, 1), (0.5, 0.3, 1.5), (6, 2, 3)])
def test_the_fit_finds_the_prior_the_topics_came_from(true: tuple[float, float, float]) -> None:
    fitted = fit_prior(_made_up(true, 20_000))
    assert (fitted.not_met, fitted.partially_met, fitted.met) == pytest.approx(true, rel=0.08)


def test_no_prior_nearby_makes_the_topics_more_likely() -> None:
    topics = _made_up((0.5, 0.3, 1.5), 300)
    fitted = fit_prior(topics)
    best = [fitted.not_met, fitted.partially_met, fitted.met]
    for place in range(3):
        for factor in (0.98, 1.02):
            other = [value * (factor if n == place else 1) for n, value in enumerate(best)]
            assert _likelihood(topics, other) < _likelihood(topics, best)


def test_a_grade_no_topic_got_stays_possible() -> None:
    fitted = fit_prior([(3, 0, 1), (0, 0, 4), (5, 0, 0)] * 50)
    assert fitted.partially_met == MIN_PRIOR
    assert min(fitted.not_met, fitted.met) > MIN_PRIOR


def test_single_answers_cannot_settle_how_sure_a_prior_is() -> None:
    """They only show how common each grade is, not whether a topic's grades are alike."""
    single: list[Counts] = [(1, 0, 0)] * 400 + [(0, 1, 0)] * 300 + [(0, 0, 1)] * 300
    several = _made_up((1, 1, 1), 200)
    enough = [counts for counts in several if sum(counts) >= 2][:100]
    for topics in (single, single + enough[:99]):
        with pytest.raises(CannotFit, match="fewer than 100 topics with 2 answers or more"):
            fit_prior(topics)
    fit_prior(single + enough)


@pytest.mark.parametrize(
    ("topics", "reason"),
    [
        ([(1, 0, 2)] * 100, "did not settle"),  # all alike
        ([(3, 0, 0), (0, 3, 0), (0, 0, 3)] * 50, "went to 0"),  # never two grades in one topic
    ],
)
def test_a_fit_without_a_best_prior_is_refused(topics: list[Counts], reason: str) -> None:
    with pytest.raises(CannotFit, match=reason):
        fit_prior(topics)


def test_the_latest_version_is_the_default_and_uniform_stays() -> None:
    assert list(PRIORS)[:3] == ["uniform", "v1", "v2"]
    assert ScoringSnapshot().priors == LATEST_PRIORS == list(PRIORS)[-1]
    assert PRIORS["uniform"] == {}


def test_a_version_never_changes() -> None:
    """Scores that name it must be the same when they are worked out again."""
    assert PRIORS["v1"] == {
        1: GradePrior(0.6514, 0.4511, 0.6238),
        2: GradePrior(0.7054, 0.3058, 0.4314),
        3: GradePrior(0.5118, 0.4527, 1.2977),
    }
    assert PRIORS["v2"] == {
        1: GradePrior(0.8615, 0.4645, 0.6489),
        2: GradePrior(0.8736, 0.3374, 0.4719),
        3: GradePrior(0.5798, 0.425, 1.1763),
    }


def test_on_held_out_runs_the_fitted_priors_are_closer_than_the_uniform_one() -> None:
    metrics = GroupedMetrics()
    for profile in PROFILES:
        metrics.add(run_batch("adaptive", profile, 20, 30, 3))
    together = metrics.groups()[-1]
    fitted, uniform = average_gap(together.uncalibrated_bands), average_gap(together.uniform_bands)
    assert fitted is not None and uniform is not None
    assert fitted < uniform


def _row(split: str = "training", level: int = 1, count: int = 100, **changes: Any) -> str:
    grades = [counts for counts in _made_up((1, 1, 1), 600) if sum(counts) >= 2]
    row = {
        "split": split,
        "policy": "adaptive",
        "profile": "random",
        "batch_runs": 10,
        "batch_seed": 7,
        "questions": 20,
        "snapshot": UNIFORM,
        "topics": [
            {"level": level, "counts": counts, "pool_counts": counts, "certain": True}
            for counts in grades[:count]
        ],
    }
    return json.dumps(row | changes) + "\n"


def _one_topic(**changes: Any) -> str:
    topic = {"level": 1, "counts": [1, 0, 2], "pool_counts": [1, 1, 3], "certain": False}
    return _row(topics=[topic | changes])


def _results(home: Path, text: str) -> Path:
    file = home / "ai-interviewer-data" / "harness" / "results.jsonl"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")
    return file


def test_fit_uses_the_training_runs_and_saves_what_a_version_needs(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = _row() + _row(level=2, count=99, policy="goal_default") + _row("held_out", count=500)
    results = _results(isolated_home, text)
    assert main(["harness", "fit"]) == 0
    output = capsys.readouterr().out
    assert "Fitted on 2 training interviews\nPolicies: adaptive, goal_default\n" in output
    assert "    2       99  uniform: fewer than 100 topics with 2 answers or more" in output
    assert (
        "From harness run --runs 10 --questions 20 --seed 7 --priors uniform --calibration none\n"
        in output
    )
    assert f"The app still uses priors {LATEST_PRIORS}" in output
    saved = json.loads(results.with_name("priors.json").read_text("utf-8"))
    assert list(saved["levels"]) == ["1"]
    assert saved["not_fitted"] == {"2": "fewer than 100 topics with 2 answers or more"}
    assert saved["source"] == {
        "runs": 10,
        "questions": 20,
        "seed": 7,
        "snapshot": UNIFORM,
    }
    assert saved["topics"] == {"1": 100, "2": 99}
    assert saved["results_sha256"] == hashlib.sha256(results.read_bytes()).hexdigest()
    version = files("interviewer") / "accuracy_priors" / "accuracy_priors_v1.json"
    assert saved.keys() == json.loads(version.read_text("utf-8")).keys()
    log = isolated_home / "ai-interviewer-data" / "logs" / "interviewer.log"
    events = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    loaded = next(event for event in events if event["event"] == "priors.loaded")
    assert loaded["latest"] == LATEST_PRIORS
    assert (events[-1]["event"], events[-1]["interviews"]) == ("priors.fit.end", 2)


def test_fit_takes_the_results_of_a_real_run(isolated_home: Path) -> None:
    command = ["harness", "run", "--policy", "goal_default", "--runs", "7", "--questions", "30"]
    assert main([*command, "--seed", "3", "--priors", "uniform"]) == 0
    assert main(["harness", "fit"]) == 0
    folder = isolated_home / "ai-interviewer-data" / "harness"
    saved = json.loads((folder / "priors.json").read_text("utf-8"))
    rows = [json.loads(line) for line in (folder / "results.jsonl").read_text("utf-8").splitlines()]
    assert saved["interviews"] == len(rows) == 7 * len(PROFILES)
    assert sum(saved["topics"].values()) == sum(len(row["topics"]) for row in rows)
    assert saved["profiles"] == sorted(PROFILES)
    assert saved["source"] == {
        "runs": 7,
        "questions": 30,
        "seed": 3,
        "snapshot": UNIFORM,
    }


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (None, "run interviewer harness run first"),
        ("", "is empty"),
        (_row(split="held_out"), "no level of"),
        (_row(count=99), "level 1: fewer than 100 topics"),
        ("{", "does not hold the results of one harness run"),
        ("[]\n", "does not hold the results of one harness run"),
        ("{}\n", "does not hold the results of one harness run"),
        (_row() + _row(batch_seed=8), "does not hold the results of one harness run"),
        (_row(split="other"), "does not hold the results of one harness run"),
        *(
            (_row() + _one_topic(**wrong), "does not hold the results of one harness run")
            for wrong in (
                {"counts": [0, 0, 0]},
                {"counts": [0, 0, -1]},
                {"counts": [2, 0, -1]},
                {"counts": [1.5, 0, 2]},
                {"counts": [True, 0, 2]},
                {"counts": [1, 2]},
                {"counts": [16, 0, 0]},
                {"level": 0},
                {"level": -1},
                {"level": "1"},
            )
        ),
    ],
)
def test_results_that_cannot_be_fitted_are_refused(
    text: str | None, message: str, isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if text is not None:
        _results(isolated_home, text)
    assert main(["harness", "fit"]) == 1
    assert message in capsys.readouterr().err
    assert not list(isolated_home.rglob("priors.json"))


@pytest.mark.parametrize("name", ["results.jsonl", "priors.json"])
def test_a_file_that_cannot_be_used_is_named(
    name: str, isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = _results(isolated_home, _row()).with_name(name)
    file.unlink(missing_ok=True)
    file.mkdir()
    assert main(["harness", "fit"]) == 1
    assert str(file) in capsys.readouterr().err


@pytest.mark.parametrize(
    "snapshot",
    [
        {},
        *({name: value for name, value in UNIFORM.items() if name != left} for left in UNIFORM),
        UNIFORM | {"rule": "skipped-is-left-out"},
        UNIFORM | {"method": "other"},
        UNIFORM | {"priors": "v999"},
        UNIFORM | {"calibration": "v999"},
        *(UNIFORM | {"delta": delta} for delta in (0, 101, "10", None)),
        UNIFORM | {"other": 1},
    ],
)
def test_a_snapshot_that_cannot_be_repeated_keeps_the_earlier_fit(
    snapshot: dict[str, Any], isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = _results(isolated_home, _row(snapshot=snapshot)).with_name("priors.json")
    file.write_text("earlier")
    assert main(["harness", "fit"]) == 1
    assert "does not hold the results of one harness run" in capsys.readouterr().err
    assert file.read_text() == "earlier"
