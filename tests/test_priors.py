import hashlib
import json
import math
import random
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

from interviewer.accuracy import LATEST_PRIORS, PRIORS, ScoringSnapshot
from interviewer.cli import main
from interviewer.estimate import GradePrior
from interviewer.harness import run_batch
from interviewer.metrics import GroupedMetrics, average_gap
from interviewer.priors import MIN_PRIOR, Counts, fit_prior
from interviewer.simulate import PROFILES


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


def test_the_latest_version_is_the_default_and_uniform_stays() -> None:
    assert list(PRIORS)[:2] == ["uniform", "v1"]
    assert ScoringSnapshot().priors == LATEST_PRIORS == list(PRIORS)[-1]
    assert PRIORS["uniform"] == {}


def test_v1_never_changes() -> None:
    """Scores that name it must be the same when they are worked out again."""
    assert PRIORS["v1"] == {
        1: GradePrior(0.6514, 0.4511, 0.6238),
        2: GradePrior(0.7054, 0.3058, 0.4314),
        3: GradePrior(0.5118, 0.4527, 1.2977),
    }


def test_on_held_out_runs_the_fitted_priors_are_closer_than_the_uniform_one() -> None:
    metrics = GroupedMetrics()
    for profile in PROFILES:
        metrics.add(run_batch("adaptive", profile, 20, 30, 3))
    together = metrics.groups()[-1]
    fitted, uniform = average_gap(together.bands), average_gap(together.uniform_bands)
    assert fitted is not None and uniform is not None
    assert fitted < uniform


def _row(split: str = "training", level: int = 1, topics: int = 100, **changes: Any) -> str:
    topic = {"level": level, "counts": [1, 0, 2]}
    row = {"split": split, "policy": "adaptive", "profile": "random", "topics": [topic] * topics}
    return json.dumps(row | changes) + "\n"


def _results(home: Path, text: str) -> Path:
    file = home / "ai-interviewer-data" / "harness" / "results.jsonl"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")
    return file


def test_fit_uses_the_training_runs_and_saves_what_a_version_needs(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = _row() + _row(level=2, topics=99, policy="goal_default") + _row("held_out", topics=500)
    results = _results(isolated_home, text)
    assert main(["harness", "fit"]) == 0
    output = capsys.readouterr().out
    assert "Fitted on 2 training interviews\nPolicies: adaptive, goal_default\n" in output
    assert "    2       99  uniform, fewer than 100 topics" in output
    assert f"The app still uses priors {LATEST_PRIORS}" in output
    saved = json.loads(results.with_name("priors.json").read_text("utf-8"))
    assert list(saved["levels"]) == ["1"]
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
    command = ["harness", "run", "--policy", "goal_default", "--runs", "5", "--questions", "15"]
    assert main([*command, "--priors", "uniform"]) == 0
    assert main(["harness", "fit"]) == 0
    folder = isolated_home / "ai-interviewer-data" / "harness"
    saved = json.loads((folder / "priors.json").read_text("utf-8"))
    rows = [json.loads(line) for line in (folder / "results.jsonl").read_text("utf-8").splitlines()]
    assert saved["interviews"] == len(rows) == 5 * len(PROFILES)
    assert sum(saved["topics"].values()) == sum(len(row["topics"]) for row in rows)
    assert saved["profiles"] == sorted(PROFILES)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (None, "run interviewer harness run first"),
        ("", "too few training interviews"),
        (_row(topics=99), "no level has 100 topics"),
        ("{", "does not hold results of harness run"),
        ("[]\n", "does not hold results of harness run"),
        ("{}\n", "does not hold results of harness run"),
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
