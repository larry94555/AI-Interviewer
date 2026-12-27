"""The Mastery Score, from the grades of the claims that were asked (Larry's scoring rule)."""

import json
import logging
import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args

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

# What an answer is worth (SCORE-4). Not answered is worth what ``counted`` makes of it.
GRADE_VALUES: dict[Grade, float] = {"Met": 1, "Partially met": 0.5, "Not met": 0}

# The name of these rules, kept with every result. Change it when the same grades would score
# differently, so that results from before cannot be taken for new ones.
SCORING_RULE = "skipped-is-wrong"

_GRADES = TypeAdapter(dict[str, Grade], config=ConfigDict(strict=True))


class GradesError(Exception):
    """The grades cannot be used. The message is written for the user."""


@dataclass(frozen=True)
class TopicScore:
    weight: TopicWeight
    score: float  # 0 to 1
    # Its claims graded Not met, Partially met and Met. Not answered counts as Not met.
    counts: tuple[int, int, int]

    @property
    def asked(self) -> int:
        """The claims that make up the score, those Not answered included (SCORE-4)."""
        return sum(self.counts)

    @property
    def reached(self) -> bool:
        return self.asked > 0

    @property
    def earned(self) -> float:
        """The part of the topic's points that counts toward the Mastery Score."""
        return self.weight.points * self.score


def counted(grade: Grade) -> Grade:
    """The grade as it counts in the scores and for a question policy (SCORE-4)."""
    return "Not met" if grade == "Not answered" else grade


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
    try:
        _check(grades, tree)
    except GradesError as error:
        raise _load_error(path, f"{path}: {error}") from error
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


def _check(grades: Mapping[str, Grade], tree: TopicTree) -> None:
    """Refuse grades that would be left out or counted twice without a word."""
    topics = [topic for _, topic in tree.walk()]
    topic_ids = {topic.id for topic in topics}
    claims = Counter(claim.id for topic in topics for claim in topic.claims)
    problems = []
    for id_, grade in grades.items():
        if grade not in get_args(Grade):
            problems.append(f"{id_} has the unknown grade {grade!r}")
        elif id_ in topic_ids:
            # Worked example 3: a topic cannot be known apart from its details.
            problems.append(f"{id_} is a topic, and only its claims can be graded")
        elif claims[id_] == 0:
            problems.append(f"{id_} is not a claim in the tree")
        elif claims[id_] > 1:
            problems.append(f"{id_} is the id of {claims[id_]} claims in the tree")
    if problems:
        lines = problems[:ERRORS_SHOWN]
        if len(problems) > ERRORS_SHOWN:
            lines.append(f"and {len(problems) - ERRORS_SHOWN} more")
        raise GradesError("the grades do not fit the topic tree:\n  " + "\n  ".join(lines))


def topic_scores(tree: TopicTree, grades: Mapping[str, Grade]) -> list[TopicScore]:
    """The score of each topic, in the order of ``walk``.

    It is the average grade of the topic's own claims that were asked. A topic with
    none was never reached: it scores 0 and is not guessed from other topics.
    Grades that do not fit the tree raise ``GradesError``, wherever they come from.
    """
    _check(grades, tree)
    scores = []
    for weight in topic_weights(tree):
        given = [counted(grades[claim.id]) for claim in weight.topic.claims if claim.id in grades]
        sample = [GRADE_VALUES[grade] for grade in given]
        score = math.fsum(sample) / len(sample) if sample else 0
        counts = (given.count("Not met"), given.count("Partially met"), given.count("Met"))
        scores.append(TopicScore(weight, score, counts))
    return scores


def mastery_score(scores: list[TopicScore]) -> float:
    """From 0 to 100, not rounded."""
    return math.fsum(score.earned for score in scores)


def reported_mastery(scores: list[TopicScore], decimals: int = 2) -> float:
    """The Mastery Score as it is shown. Only a full score in every topic gives 100.

    Half up, as a spreadsheet rounds: 11.625 is 11.63, where Python alone would give 11.62.
    Anything less than full mastery that would round to 100 is 99.99 (with 2 decimals).
    """
    return reported_points(
        mastery_score(scores), all(score.score == 1 for score in scores), decimals
    )


def reported_reach(scores: list[TopicScore], decimals: int = 2) -> float:
    """The points, out of 100, of the topics that were reached (SCORE-9), as they are shown.

    Rounded like the Mastery Score: only an interview that reached every topic gives 100.
    """
    points = math.fsum(score.weight.points for score in scores if score.reached)
    return reported_points(points, all(score.reached for score in scores), decimals)


def reported_points(points: float, full: bool, decimals: int = 2) -> float:
    """Rounded half up. Only ``full`` gives 100: anything less stays just below it."""
    unit: int = 10**decimals
    rounded = math.floor(round(points * unit, 6) + 0.5)
    if not full:
        rounded = min(rounded, 100 * unit - 1)
    return rounded / unit
