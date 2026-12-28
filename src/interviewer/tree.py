"""The topic tree (``topics.json``): what a person who masters the content knows."""

import logging
import math
import random
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    StringConstraints,
    Tag,
    ValidationError,
    model_validator,
)

from interviewer.logs import log_event

# The shape rules (TOPIC-3): fewest and most.
MAIN_TOPICS = (3, 8)
SUBTOPICS = (2, 8)  # of a topic that has any
CLAIMS = (5, 15)

# Points for each level, by the number of levels in the tree (SCORE-2).
DEFAULT_SHARES: dict[int, tuple[float, ...]] = {
    1: (100,),
    2: (80, 20),
    3: (62, 31, 7),
    4: (56, 28, 13, 3),
}

ERRORS_SHOWN = 5

# Such as A.1.2 for a topic and A.1.2-c3 for a claim. The audit spreadsheets count rows by id, and
# they change freer ids: 1.10 becomes the number 1.1, JAN-1 a date, and * matches any text.
TopicId = Annotated[str, StringConstraints(pattern=r"^[A-Z](\.[0-9]+)*$")]
ClaimId = Annotated[str, StringConstraints(pattern=r"^[A-Z](\.[0-9]+)*-c[0-9]+$")]
Text = Annotated[str, StringConstraints(pattern=r"\S")]  # not blank


class TreeError(Exception):
    """The topic tree cannot be used. The message is written for the user."""


class _Model(BaseModel):
    # strict: a file must hold what the JSON schema says, such as 5 and not "5".
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class LineSource(_Model):
    file: Text
    first_line: int = Field(ge=1)
    last_line: int = Field(ge=1)

    @model_validator(mode="after")
    def _in_order(self) -> Self:  # the one rule that the JSON schema cannot hold
        if self.last_line < self.first_line:
            raise ValueError("last_line is before first_line")
        return self


class PageSource(_Model):
    file: Text
    page: int = Field(ge=1)


class TimeSource(_Model):
    file: Text
    seconds: float = Field(ge=0)  # from the start of a recording


def _source_kind(source: object) -> str | None:
    """Pick the kind first, so that an error is about that kind and not about all three."""
    names = source if isinstance(source, dict) else getattr(source, "__dict__", {})
    if "first_line" in names or "last_line" in names:
        return "lines"
    return next((name for name in ("page", "seconds") if name in names), None)


# Where in the content a claim comes from.
Source = Annotated[
    Annotated[LineSource, Tag("lines")]
    | Annotated[PageSource, Tag("page")]
    | Annotated[TimeSource, Tag("seconds")],
    Discriminator(
        _source_kind,
        custom_error_type="source_kind",
        custom_error_message="needs one of: first_line and last_line, page, seconds",
    ),
]


class Claim(_Model):
    """A short, checkable statement; the basis of a question."""

    id: ClaimId
    text: Text
    source: Source
    difficulty: Literal["easy", "medium", "hard"]


class Topic(_Model):
    id: TopicId
    title: Text
    claims: tuple[Claim, ...]  # its question pool
    subtopics: tuple["Topic", ...] = ()


class MainTopic(Topic):
    """A level 1 topic: the only kind that can count for more than its siblings."""

    # Relative: 2 counts twice as much as 1.
    importance: float = Field(default=1, gt=0, le=100)


class TopicTree(_Model):
    """``TopicTree.model_json_schema()`` is the JSON schema of ``topics.json``."""

    topics: tuple[MainTopic, ...]
    # This content's own points for each level, from level 1 down. None: the default shares.
    level_shares: tuple[Annotated[float, Field(gt=0, le=100)], ...] | None = None
    # Of the content that the claims' sources are about. None: not known.
    content_hash: str | None = None
    # The lines that the plan left out of the interview. None: not known, in an older tree.
    left_out: tuple[LineSource, ...] | None = None
    # Whether the user wants to look the tree over before an interview.
    needs_review: bool = True

    def depth(self) -> int:
        """The number of levels."""
        return max((level for level, _ in self.walk()), default=0)

    def walk(self) -> Iterator[tuple[int, Topic]]:
        """Every topic with its level (1 for a main topic), each one before its subtopics."""
        waiting: list[tuple[int, Topic]] = [(1, topic) for topic in reversed(self.topics)]
        while waiting:
            level, topic = waiting.pop()
            yield level, topic
            waiting += [(level + 1, subtopic) for subtopic in reversed(topic.subtopics)]


def load_tree(path: Path) -> TopicTree:
    """Read a tree. It matches the schema, but may still break the shape rules."""
    try:
        # utf-8-sig: Windows PowerShell 5.1 writes a byte order mark.
        tree = TopicTree.model_validate_json(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise _load_error(path, f"cannot read {path}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise _load_error(path, f"{path} is not saved as UTF-8 text") from error
    except ValidationError as error:
        raise _load_error(path, f"{path} is not a topic tree:{explain(error)}") from error
    topics = [topic for _, topic in tree.walk()]
    log_event(
        logging.INFO,
        "tree.loaded",
        file=path,
        topics=len(topics),
        levels=tree.depth(),
        claims=sum(len(topic.claims) for topic in topics),
    )
    return tree


def check_fits(tree: TopicTree, content: str, file: Path) -> None:
    """Refuse a tree that was not made from the content with this hash."""
    if tree.content_hash != content:
        log_event(logging.ERROR, "tree.stale", file=file)
        raise TreeError(
            f"{file} was not made from the content as it is now, so its claims may lead to the "
            "wrong lines. It is kept as it is. To build a new one, move it to another folder and "
            "run `interviewer topics build`"
        )


def _load_error(path: Path, message: str) -> TreeError:
    log_event(logging.ERROR, "tree.load_error", file=path)
    return TreeError(message)


def explain(error: ValidationError) -> str:
    errors = error.errors(include_url=False, include_input=False)
    lines = []
    for item in errors[:ERRORS_SHOWN]:
        place = "".join(f"[{at}]" if isinstance(at, int) else f".{at}" for at in item["loc"])
        lines.append(f"\n  {place.removeprefix('.') or 'the file'}: {item['msg']}")
    if len(errors) > ERRORS_SHOWN:
        lines.append(f"\n  and {len(errors) - ERRORS_SHOWN} more")
    return "".join(lines)


def normalized(text: str) -> str:
    """The same for claims that say the same, word for word."""
    return " ".join(text.casefold().split())


def shape_problems(tree: TopicTree, claims: bool = True) -> list[tuple[str, str]]:
    """Every broken shape rule, as the node that breaks it and what is wrong.

    With ``claims`` False the number of claims is not checked: they are still to be written.
    """
    problems = []

    def check_count(node: str, count: int, what: str, limits: tuple[int, int]) -> None:
        fewest, most = limits
        if not fewest <= count <= most:
            problems.append((node, f"{count} {what}, must be {fewest} to {most}"))

    def check_id(node: str, id_: str, seen: set[str]) -> None:
        if id_ in seen:
            problems.append((node, f"the id {id_} is used more than once"))
        seen.add(id_)

    topic_ids: set[str] = set()
    claim_ids: set[str] = set()
    check_count("level 1", len(tree.topics), "topics", MAIN_TOPICS)
    for _, topic in tree.walk():
        node = f"{topic.id} {topic.title!r}"
        check_id(node, topic.id, topic_ids)
        if topic.subtopics:
            check_count(node, len(topic.subtopics), "subtopics", SUBTOPICS)
        if claims:
            check_count(node, len(topic.claims), "claims", CLAIMS)
        for claim in topic.claims:
            check_id(node, claim.id, claim_ids)
    if tree.topics:  # an empty tree is reported above
        try:
            level_shares(tree)
        except TreeError as error:
            problems.append(("level shares", str(error)))
    return problems


def level_shares(tree: TopicTree) -> tuple[float, ...]:
    """The points of each level, from level 1 down: the tree's own, or the default."""
    depth = tree.depth()
    shares = tree.level_shares
    if shares is None:
        if depth not in DEFAULT_SHARES:
            raise TreeError(
                f"there is no default for {depth} levels, only for 1 to {max(DEFAULT_SHARES)}; "
                "set level_shares in the tree"
            )
        return DEFAULT_SHARES[depth]
    if len(shares) != depth:
        hint = "; correct it, or remove it for the default" if depth in DEFAULT_SHARES else ""
        raise TreeError(
            f"level_shares has {len(shares)} shares, but the tree has {depth} levels{hint}"
        )
    total = math.fsum(shares)
    if not math.isclose(total, 100, abs_tol=1e-9):
        raise TreeError(f"level_shares adds to {total:.10g}, must be 100")
    return shares


@dataclass(frozen=True)
class TopicWeight:
    level: int
    topic: Topic
    points: float  # those of all topics add to 100


def topic_weights(tree: TopicTree) -> list[TopicWeight]:
    """What each topic counts for, in the order of ``walk``.

    Main topics split a level's points by importance, subtopics split their parent's part equally.
    A topic with no subtopics also takes the points of the levels below it (SCORE-3).
    """
    shares = level_shares(tree)
    importance = math.fsum(topic.importance for topic in tree.topics)
    weights = []
    # part: the fraction of every level's points that goes to the topic's branch.
    waiting: list[tuple[int, Topic, float]] = [
        (1, topic, topic.importance / importance) for topic in reversed(tree.topics)
    ]
    while waiting:
        level, topic, part = waiting.pop()
        own = shares[level - 1 : level] if topic.subtopics else shares[level - 1 :]
        weights.append(TopicWeight(level, topic, part * math.fsum(own)))
        waiting += [
            (level + 1, subtopic, part / len(topic.subtopics))
            for subtopic in reversed(topic.subtopics)
        ]
    return weights


def synthetic_tree(seed: int, levels: int = 3) -> TopicTree:
    """A made up tree that keeps the shape rules, for tests and the harness.

    The same seed gives the same tree. One branch goes down all the levels; the others stop early
    at random, so that there are shallow branches too.
    """
    rng = random.Random(seed)

    def topic(id_: str, level: int, deepest: bool) -> Topic:
        count = 0
        if level < levels and (deepest or rng.random() < 0.75):
            count = rng.randint(*SUBTOPICS)
        return Topic(
            id=id_,
            title=f"Topic {id_}",
            claims=tuple(claim(f"{id_}-c{n}") for n in range(1, rng.randint(*CLAIMS) + 1)),
            subtopics=tuple(
                topic(f"{id_}.{n}", level + 1, deepest and n == 1) for n in range(1, count + 1)
            ),
        )

    def claim(id_: str) -> Claim:
        line = rng.randint(1, 500)
        return Claim(
            id=id_,
            text=f"Statement {id_}",
            source=LineSource(file="synthetic.md", first_line=line, last_line=line + 5),
            difficulty=rng.choice(("easy", "medium", "hard")),
        )

    letters = "ABCDEFGH"[: rng.randint(*MAIN_TOPICS)]
    return TopicTree(
        topics=tuple(MainTopic(**dict(topic(letter, 1, letter == "A"))) for letter in letters)
    )
