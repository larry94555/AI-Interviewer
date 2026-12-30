"""Work out the scores of an interview again and compare them with the saved ones (AUDIT-5).

They follow from the saved grades, the interview's own topic tree and its scoring snapshot, never
from the newest priors or calibration. So the same numbers must come out at any later time, to the
last digit if Python and the computer are the same too. Nothing is saved, and Claude is not used.
"""

import json
import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from interviewer.final_scores import FinalScores
from interviewer.gate import SCORES_FILE, add_scores, check_interview
from interviewer.interview_store import InterviewError, load_info
from interviewer.logs import log_event
from interviewer.scoring_inputs import one_grading, scoring_snapshot
from interviewer.tree import explain

_NOTHING = "nothing"


@dataclass(frozen=True)
class Difference:
    name: str  # where in scores.json, such as topics[2 B].score
    saved: str
    now: str


@dataclass(frozen=True)
class Verification:
    saved: FinalScores
    now: FinalScores
    differences: tuple[Difference, ...]

    @property
    def same_runtime(self) -> bool:
        """Only then must even the last digits be the same. False also if it was not saved."""
        return self.saved.runtime == self.now.runtime


def verify_scores(folder: Path) -> Verification:
    """``InterviewError`` or ``TreeError``: there are no scores to compare, or none can be made."""
    start = time.perf_counter()
    folder = folder.resolve()  # its name is the id of the interview
    scoring_snapshot(folder, load_info(folder))
    with one_grading(folder):  # so that no other command changes the files meanwhile
        saved = _load_scores(folder / SCORES_FILE)
        interview, grading, result = check_interview(folder)
        if grading.ended != saved.graded:
            raise InterviewError(
                f"The grades in {folder} are not those that {SCORES_FILE} is from: run "
                "`interviewer gate` first"
            )
        now = add_scores(interview, grading, result).scores
    if now is None:
        reasons = "".join(f"\n  {failure.reason}" for failure in result.failures)
        raise InterviewError(f"The scores of {folder} cannot be worked out again:{reasons}")
    verification = Verification(saved, now, _differences(saved, now))
    log_event(
        logging.WARNING if verification.differences else logging.INFO,
        "audit.verify",
        file=folder / SCORES_FILE,
        differences=len(verification.differences),
        same_runtime=verification.same_runtime,
        topics=len(now.topics),
        seconds=round(time.perf_counter() - start, 3),
    )
    return verification


def _load_scores(file: Path) -> FinalScores:
    try:
        return FinalScores.model_validate_json(file.read_bytes())
    except FileNotFoundError as error:
        raise InterviewError(f"There is no {file}: run `interviewer gate` first") from error
    except OSError as error:
        raise InterviewError(f"cannot read {file}: {error.strerror}") from error
    except ValidationError as error:
        raise InterviewError(f"{file}: it is damaged:{explain(error)}") from error


def _differences(saved: FinalScores, now: FinalScores) -> tuple[Difference, ...]:
    """Exact: also in the last digit of a number."""
    before, after = _numbers(saved), _numbers(now)
    return tuple(
        Difference(name, before.get(name, _NOTHING), after.get(name, _NOTHING))
        for name in before | after
        if before.get(name) != after.get(name)
    )


def _numbers(scores: FinalScores) -> dict[str, str]:
    """Each value by its place. A number is written so that no digit is lost."""
    # Another version of the app may work the scores out, or say in other words what is wrong.
    # Whether the runtime is another one is told apart, in ``same_runtime``.
    values = scores.model_dump(
        mode="json", exclude={"version": True, "runtime": True, "problems": {"__all__": {"reason"}}}
    )
    return {name: json.dumps(value, ensure_ascii=False) for name, value in _flat("", values)}


def _flat(name: str, value: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from _flat(f"{name}.{key}" if name else key, inner)
    elif isinstance(value, list) and value:  # an empty one is a value too: null is another
        for number, inner in enumerate(value, start=1):
            yield from _flat(f"{name}[{number}{_id(inner)}]", inner)
    else:
        yield name, value


def _id(entry: Any) -> str:
    """The claim or the topic that an entry of a list is about."""
    if not isinstance(entry, dict):
        return ""
    id_ = entry.get("claim_id") or entry.get("topic_id")
    return f" {id_}" if id_ else ""
