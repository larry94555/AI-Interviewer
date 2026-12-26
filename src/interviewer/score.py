"""The Mastery Score, from the grades of the claims that were asked (Larry's scoring rule)."""

import json
import logging
import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, TypeAdapter, ValidationError

from interviewer.logs import log_event
from interviewer.tree import (
    ERRORS_SHOWN,
    TopicTree,
    TopicWeight,
    explain,
    topic_weights,
)

Grade = Literal["Met", "Partially met", "Not met", "Not answered"]

# What an answer is worth (SCORE-4). Not answered has no value: it is left out of the sample.
GRADE_VALUES: dict[Grade, float] = {"Met": 1, "Partially met": 0.5, "Not met": 0}

_GRADES = TypeAdapter(dict[str, Grade], config=ConfigDict(strict=True))


class GradesError(Exception):
    """The grades cannot be used. The message is written for the user."""


@dataclass(frozen=True)
class TopicScore:
    weight: TopicWeight
    score: float  # 0 to 1

    @property
    def earned(self) -> float:
        """The part of the topic's points that counts toward the Mastery Score."""
        return self.weight.points * self.score


def load_grades(path: Path, tree: TopicTree) -> dict[str, Grade]:
    """Read grades: a JSON object with the grade of each asked claim of the tree, by claim id."""
    try:
        # utf-8-sig: Windows PowerShell 5.1 writes a byte order mark.
        text = path.read_text(encoding="utf-8-sig")
        grades = _GRADES.validate_python(json.loads(text, object_pairs_hook=_no_repeats))
    except OSError as error:
        raise _load_error(path, f"cannot read {path}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise _load_error(path, f"{path} is not saved as UTF-8 text") from error
    except ValidationError as error:
        raise _load_error(path, f"{path} does not hold grades:{explain(error)}") from error
    except (ValueError, RecursionError) as error:
        raise _load_error(path, f"{path} does not hold grades: {error}") from error
    problems = _id_problems(grades, tree)
    if problems:
        shown = "".join(f"\n  {problem}" for problem in problems[:ERRORS_SHOWN])
        more = len(problems) - ERRORS_SHOWN
        raise _load_error(
            path,
            f"{path} does not fit the topic tree:{shown}" + (f"\n  and {more} more" * (more > 0)),
        )
    log_event(logging.INFO, "grades.loaded", file=path, grades=len(grades))
    return grades


def _load_error(path: Path, message: str) -> GradesError:
    log_event(logging.ERROR, "grades.load_error", file=path)
    return GradesError(message)


def _no_repeats(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Refuse a claim graded twice; plain JSON reading would keep the last grade silently."""
    for name, count in Counter(name for name, _ in pairs).items():
        if count > 1:
            raise ValueError(f"{name} is in it {count} times")
    return dict(pairs)


def _id_problems(grades: Mapping[str, Grade], tree: TopicTree) -> list[str]:
    topics = [topic for _, topic in tree.walk()]
    topic_ids = {topic.id for topic in topics}
    claims = Counter(claim.id for topic in topics for claim in topic.claims)
    problems = []
    for id_ in grades:
        if id_ in topic_ids:
            # Worked example 3: a topic cannot be known apart from its details.
            problems.append(f"{id_} is a topic, and only its claims can be graded")
        elif claims[id_] == 0:
            problems.append(f"{id_} is not a claim in the tree")
        elif claims[id_] > 1:
            problems.append(f"{id_} is the id of {claims[id_]} claims in the tree")
    return problems


def topic_scores(tree: TopicTree, grades: Mapping[str, Grade]) -> list[TopicScore]:
    """The score of each topic, in the order of ``walk``.

    It is the average grade of the topic's own claims that were asked and answered. A topic with
    none was never reached: it scores 0 and is not guessed from other topics.
    """
    scores = []
    for weight in topic_weights(tree):
        given = [grades[claim.id] for claim in weight.topic.claims if claim.id in grades]
        sample = [GRADE_VALUES[grade] for grade in given if grade in GRADE_VALUES]
        scores.append(TopicScore(weight, math.fsum(sample) / len(sample) if sample else 0))
    return scores


def mastery_score(scores: list[TopicScore]) -> float:
    """From 0 to 100. Only a full score in every topic gives 100."""
    return math.fsum(score.earned for score in scores)
