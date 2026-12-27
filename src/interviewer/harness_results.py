"""Reads the training interviews of a ``harness run``, to fit the Accuracy Score on (EVAL-4).

Every line is checked, because what is fitted on them can become part of the app.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    NonNegativeInt,
    PositiveInt,
    model_validator,
)

from interviewer.accuracy import ScoringSnapshot, is_certain
from interviewer.estimate import MAX_POOL

Counts = tuple[int, int, int]


class FitError(Exception):
    """Nothing can be fitted, or the fit cannot be saved. The message is written for the user."""


@dataclass(frozen=True)
class Source:
    """The settings of the ``harness run`` a fit is based on, to run it again."""

    runs: int
    questions: int
    seed: int
    snapshot: ScoringSnapshot


def _count_per_grade(counts: Counts) -> Counts:
    if not 1 <= sum(counts) <= MAX_POOL:
        raise ValueError(f"a reached topic has 1 to {MAX_POOL} grades")
    return counts


_Counts = Annotated[
    tuple[NonNegativeInt, NonNegativeInt, NonNegativeInt], AfterValidator(_count_per_grade)
]


class Topic(BaseModel):
    model_config = ConfigDict(strict=True)

    level: PositiveInt
    counts: _Counts
    pool_counts: _Counts
    certain: bool

    @model_validator(mode="after")
    def _asked_from_the_pool(self) -> Self:
        if any(asked > all_ for asked, all_ in zip(self.counts, self.pool_counts, strict=True)):
            raise ValueError("a topic has no more grades asked than in all")
        return self


class _Snapshot(BaseModel):
    """All of them are required, because ``ScoringSnapshot`` fills in what is missing."""

    model_config = ConfigDict(strict=True, extra="forbid")

    rule: str
    method: str
    priors: str
    calibration: str
    delta: float


class Interview(BaseModel):
    """What a fit needs of a line of the results. The rest of the line is not looked at."""

    model_config = ConfigDict(strict=True)

    policy: str
    profile: str
    split: Literal["training", "held_out"]
    batch_runs: PositiveInt
    batch_seed: int
    questions: PositiveInt
    snapshot: _Snapshot
    topics: list[Topic]


@dataclass(frozen=True)
class Training:
    interviews: list[Interview]  # only the training ones
    policies: list[str]
    profiles: list[str]
    source: Source
    results_sha256: str


def read_training(results_file: Path) -> Training:
    """The training interviews in the results of ``harness run``."""
    interviews = []
    policies, profiles = set(), set()
    source: Source | None = None
    digest = hashlib.sha256()
    try:
        with results_file.open("rb") as lines:
            for line in lines:
                digest.update(line)
                row = Interview.model_validate_json(line)
                snapshot = ScoringSnapshot(**row.snapshot.model_dump())  # refuses unknown values
                row_source = Source(row.batch_runs, row.questions, row.batch_seed, snapshot)
                if source not in (None, row_source):
                    raise ValueError("the lines come from different runs")
                source = row_source
                for topic in row.topics:
                    size = sum(topic.pool_counts)
                    if topic.certain != is_certain(topic.counts, size, snapshot.delta):
                        raise ValueError("certain does not follow from the grades")
                policies.add(row.policy)
                profiles.add(row.profile)
                if row.split == "training":
                    interviews.append(row)
    except FileNotFoundError as error:
        raise FitError(f"there is no {results_file}: run interviewer harness run first") from error
    except OSError as error:
        raise FitError(f"cannot read {results_file}: {error.strerror}") from error
    except ValueError as error:
        raise FitError(
            f"{results_file} does not hold the results of one harness run of this version: "
            "run interviewer harness run again"
        ) from error
    if source is None:
        raise FitError(f"{results_file} is empty: run interviewer harness run again")
    return Training(interviews, sorted(policies), sorted(profiles), source, digest.hexdigest())


def save_fit(fit: Mapping[str, Any], file: Path) -> None:
    try:
        file.write_text(json.dumps(fit, indent=2) + "\n", encoding="utf-8", newline="\n")
    except OSError as error:
        raise FitError(f"cannot write {file}: {error.strerror}") from error
