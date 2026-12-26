"""The priors of the Accuracy Score: their saved versions, and fitting new ones (SCORE-10).

A prior is fitted by empirical Bayes: it is the one that makes the grades of many earlier
interviews most likely. Only the grades asked are used, because a real interview has no others.
"""

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, astuple, dataclass
from importlib.resources import files
from pathlib import Path

from interviewer.estimate import GradePrior

Counts = tuple[int, int, int]

# The priors of each level of the tree. A level that is left out has the uniform one.
LevelPriors = Mapping[int, GradePrior]

UNIFORM = "uniform"

# A level with fewer topics than this keeps the uniform prior: too few to fit three numbers on.
MIN_TOPICS = 100

# A grade that no topic got would be fitted as impossible, which it is not.
MIN_PRIOR = 0.01

DECIMALS = 4
MAX_STEPS = 20_000


class PriorsError(Exception):
    """The priors cannot be fitted or saved. The message is written for the user."""


@dataclass(frozen=True)
class Fit:
    """New priors and what they were fitted on. Saved as it is, in JSON."""

    levels: LevelPriors
    topics: Mapping[int, int]  # how many each level had, also a level with too few
    interviews: int
    policies: Sequence[str]
    profiles: Sequence[str]
    results_sha256: str


def load_versions() -> dict[str, LevelPriors]:
    """Every version that comes with the app, from old to new: uniform, v1, v2 and so on."""
    versions: dict[str, LevelPriors] = {UNIFORM: {}}
    folder = files("interviewer") / "accuracy_priors"
    while (file := folder / f"accuracy_priors_v{len(versions)}.json").is_file():
        levels = json.loads(file.read_text(encoding="utf-8"))["levels"]
        versions[f"v{len(versions)}"] = {
            int(level): GradePrior(**prior) for level, prior in levels.items()
        }
    return versions


def fit_prior(topics: Sequence[Counts]) -> GradePrior:
    """The most likely prior for topics with these grade counts, by Minka's fixed point steps."""
    # How many topics have more than n answers with each grade, and more than n answers in all.
    more = [_more_than([counts[grade] for counts in topics]) for grade in range(3)]
    more_in_all = _more_than([sum(counts) for counts in topics])
    prior = [1.0, 1.0, 1.0]
    for _ in range(MAX_STEPS):
        expected = _pull(more_in_all, math.fsum(prior))
        new = [
            max(MIN_PRIOR, value * _pull(more[grade], value) / expected)
            for grade, value in enumerate(prior)
        ]
        done = all(math.isclose(a, b, rel_tol=1e-9) for a, b in zip(new, prior, strict=True))
        prior = new
        if done:
            break
    return GradePrior(*(round(value, DECIMALS) for value in prior))


def _more_than(numbers: Sequence[int]) -> list[int]:
    return [sum(number > n for number in numbers) for n in range(max(numbers))]


def _pull(more: Sequence[int], value: float) -> float:
    return math.fsum(count / (value + n) for n, count in enumerate(more))


def fit_results(results_file: Path) -> Fit:
    """Fit each level on the training interviews in the results of ``harness run``."""
    topics: dict[int, list[Counts]] = defaultdict(list)
    policies, profiles = set(), set()
    interviews = 0
    digest = hashlib.sha256()
    try:
        with results_file.open("rb") as lines:
            for line in lines:
                digest.update(line)
                row = json.loads(line)
                if row["split"] != "training":
                    continue
                interviews += 1
                policies.add(row["policy"])
                profiles.add(row["profile"])
                for topic in row["topics"]:
                    not_met, partially_met, met = topic["counts"]
                    topics[topic["level"]].append((not_met, partially_met, met))
    except FileNotFoundError as error:
        raise PriorsError(
            f"there is no {results_file}: run interviewer harness run first"
        ) from error
    except OSError as error:
        raise PriorsError(f"cannot read {results_file}: {error.strerror}") from error
    except (KeyError, TypeError, ValueError) as error:
        raise PriorsError(f"{results_file} does not hold results of harness run") from error
    levels = {
        level: fit_prior(counts)
        for level, counts in sorted(topics.items())
        if len(counts) >= MIN_TOPICS
    }
    if not levels:
        raise PriorsError(
            f"{results_file} has too few training interviews: no level has {MIN_TOPICS} topics"
        )
    return Fit(
        levels=levels,
        topics={level: len(counts) for level, counts in sorted(topics.items())},
        interviews=interviews,
        policies=sorted(policies),
        profiles=sorted(profiles),
        results_sha256=digest.hexdigest(),
    )


def save_fit(fit: Fit, file: Path) -> None:
    try:
        file.write_text(json.dumps(asdict(fit), indent=2) + "\n", encoding="utf-8", newline="\n")
    except OSError as error:
        raise PriorsError(f"cannot write {file}: {error.strerror}") from error


def shown(prior: GradePrior) -> str:
    return " / ".join(f"{value:g}" for value in astuple(prior))
