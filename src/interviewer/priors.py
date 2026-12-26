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
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, NonNegativeInt, PositiveInt

from interviewer.estimate import MAX_POOL, GradePrior

Counts = tuple[int, int, int]

# The priors of each level of the tree. A level that is left out has the uniform one.
LevelPriors = Mapping[int, GradePrior]

UNIFORM = "uniform"

# A level with fewer topics than this keeps the uniform prior: too few to fit three numbers on.
# Only topics with 2 answers or more count, because one answer says nothing about how alike the
# grades within a topic are, and so nothing about how sure a prior may be.
MIN_TOPICS = 100

# A grade that no topic got would be fitted as impossible, which it is not.
MIN_PRIOR = 0.01

DECIMALS = 4
MAX_STEPS = 20_000


class PriorsError(Exception):
    """The priors cannot be fitted or saved. The message is written for the user."""


class CannotFit(Exception):
    """These topics do not settle a prior. The message is the reason, for the user."""


@dataclass(frozen=True)
class Source:
    """The settings of the ``harness run`` a fit is based on, to run it again."""

    runs: int
    questions: int
    seed: int
    snapshot: Mapping[str, str | int | float]


@dataclass(frozen=True)
class Fit:
    """New priors and what they were fitted on. Saved as it is, in JSON."""

    levels: LevelPriors
    not_fitted: Mapping[int, str]  # the levels that keep the uniform prior, and why
    topics: Mapping[int, int]  # how many each level had, fitted or not
    interviews: int
    policies: Sequence[str]
    profiles: Sequence[str]
    source: Source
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
    """The most likely prior for topics with these grade counts, by Minka's fixed point steps.

    Raises ``CannotFit`` if they do not settle one, never a prior that only looks fitted.
    """
    if sum(sum(counts) >= 2 for counts in topics) < MIN_TOPICS:
        raise CannotFit(f"fewer than {MIN_TOPICS} topics with 2 answers or more")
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
    else:  # as when all topics are alike: then the more sure the prior, the better it fits
        raise CannotFit("the numbers did not settle")
    if any(value == MIN_PRIOR and more[grade] for grade, value in enumerate(prior)):
        raise CannotFit("the numbers of grades that were given went to 0")
    return GradePrior(*(round(value, DECIMALS) for value in prior))


def _more_than(numbers: Sequence[int]) -> list[int]:
    return [sum(number > n for number in numbers) for n in range(max(numbers))]


def _pull(more: Sequence[int], value: float) -> float:
    return math.fsum(count / (value + n) for n, count in enumerate(more))


def _count_per_grade(counts: Counts) -> Counts:
    if not 1 <= sum(counts) <= MAX_POOL:
        raise ValueError(f"a reached topic has 1 to {MAX_POOL} grades")
    return counts


class _Topic(BaseModel):
    model_config = ConfigDict(strict=True)

    level: PositiveInt
    counts: Annotated[
        tuple[NonNegativeInt, NonNegativeInt, NonNegativeInt], AfterValidator(_count_per_grade)
    ]


class _Row(BaseModel):
    """What the fit needs of a line of the results. The rest of the line is not looked at."""

    model_config = ConfigDict(strict=True)

    policy: str
    profile: str
    split: Literal["training", "held_out"]
    batch_runs: PositiveInt
    batch_seed: int
    questions: PositiveInt
    snapshot: dict[str, str | int | float]
    topics: list[_Topic]


def fit_results(results_file: Path) -> Fit:
    """Fit each level on the training interviews in the results of ``harness run``."""
    topics: dict[int, list[Counts]] = defaultdict(list)
    policies, profiles = set(), set()
    interviews = 0
    source: Source | None = None
    digest = hashlib.sha256()
    try:
        with results_file.open("rb") as lines:
            for line in lines:
                digest.update(line)
                row = _Row.model_validate_json(line)
                row_source = Source(row.batch_runs, row.questions, row.batch_seed, row.snapshot)
                if source not in (None, row_source):
                    raise ValueError("the lines come from different runs")
                source = row_source
                policies.add(row.policy)
                profiles.add(row.profile)
                if row.split == "training":
                    interviews += 1
                    for topic in row.topics:
                        topics[topic.level].append(topic.counts)
    except FileNotFoundError as error:
        raise PriorsError(
            f"there is no {results_file}: run interviewer harness run first"
        ) from error
    except OSError as error:
        raise PriorsError(f"cannot read {results_file}: {error.strerror}") from error
    except ValueError as error:
        raise PriorsError(
            f"{results_file} does not hold the results of one harness run of this version: "
            "run interviewer harness run again"
        ) from error
    levels: dict[int, GradePrior] = {}
    not_fitted: dict[int, str] = {}
    for level, counts in sorted(topics.items()):
        try:
            levels[level] = fit_prior(counts)
        except CannotFit as reason:
            not_fitted[level] = str(reason)
    if source is None or not levels:
        reasons = "".join(f"; level {level}: {reason}" for level, reason in not_fitted.items())
        raise PriorsError(f"no level of {results_file} can be fitted{reasons}")
    return Fit(
        levels=levels,
        not_fitted=not_fitted,
        topics={level: len(counts) for level, counts in sorted(topics.items())},
        interviews=interviews,
        policies=sorted(policies),
        profiles=sorted(profiles),
        source=source,
        results_sha256=digest.hexdigest(),
    )


def save_fit(fit: Fit, file: Path) -> None:
    try:
        file.write_text(json.dumps(asdict(fit), indent=2) + "\n", encoding="utf-8", newline="\n")
    except OSError as error:
        raise PriorsError(f"cannot write {file}: {error.strerror}") from error


def shown(prior: GradePrior) -> str:
    return " / ".join(f"{value:g}" for value in astuple(prior))
