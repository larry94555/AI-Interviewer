"""The folder of each interview (STORE-1): what was said, what was asked and why, and with what.

``interview.json`` holds the settings, ``topics.json`` the topic tree as it was at the start,
``transcript.jsonl`` a line for each turn, and ``policy.jsonl`` a line for each move of the question
policy. A line that was saved stays, however the app ends, and is never changed.
"""

import logging
import os
import platform
import secrets
import time
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import BinaryIO, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    NonNegativeInt,
    PositiveInt,
    ValidationError,
    model_validator,
)

from interviewer import __version__
from interviewer.accuracy import DEFAULT_SNAPSHOT, SavedSnapshot, ScoringSnapshot
from interviewer.config import Settings
from interviewer.logs import log_event
from interviewer.model_config import ModelConfig
from interviewer.policy import INTERVIEW_POLICY, Move
from interviewer.tree import TopicTree, TreeError, explain, load_tree
from interviewer.tree_edit import TREE_FILE, read_tree

INFO_FILE = "interview.json"
TRANSCRIPT_FILE = "transcript.jsonl"
POLICY_FILE = "policy.jsonl"


class InterviewError(Exception):
    """An interview cannot be saved or read. The message is written for the user."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class InterviewInfo(_Model):
    """What the interview ran with. With the grades, the policy gives the same moves again."""

    created: AwareDatetime
    content: str  # the name of the workspace
    models: dict[str, str]  # by role
    versions: dict[str, str]  # of the programs
    prompts: str  # the version of the interviewer's prompts
    policy: str
    seed: int
    expected_questions: PositiveInt
    snapshot: SavedSnapshot


class Turn(_Model):
    """One question or answer, or another thing that one of the two said."""

    number: PositiveInt  # from 1, in the order said
    speaker: Literal["interviewer", "user"]
    text: str
    started: AwareDatetime
    ended: AwareDatetime
    # If it was interrupted: how many characters of the text were said by then.
    interrupted_at: NonNegativeInt | None = None

    @model_validator(mode="after")
    def _within_the_text(self) -> Self:
        if self.interrupted_at is not None and self.interrupted_at > len(self.text):
            raise ValueError("interrupted_at is after the end of the text")
        return self


class SavedMove(_Model):
    """The claim that the policy chose to ask about, and why."""

    number: PositiveInt  # from 1
    time: AwareDatetime
    turn: PositiveInt  # the turn that asks it. If the app ended before it, there is none
    topic_id: str
    claim_id: str
    reason: str


class Interview:
    """A saved interview. Only one at a time may add to it."""

    def __init__(
        self,
        folder: Path,
        info: InterviewInfo,
        tree: TopicTree,
        turns: "_Lines[Turn]",
        moves: "_Lines[SavedMove]",
    ) -> None:
        self.folder = folder
        self.info = info
        self.tree = tree
        self._turns = turns
        self._moves = moves

    @property
    def turns(self) -> tuple[Turn, ...]:
        return tuple(self._turns.saved)

    @property
    def moves(self) -> tuple[SavedMove, ...]:
        return tuple(self._moves.saved)

    def add_move(self, move: Move) -> SavedMove:
        """Save the policy's move, before the turn that asks its question."""
        saved = SavedMove(
            number=len(self._moves.saved) + 1,
            time=datetime.now(UTC),
            turn=len(self._turns.saved) + 1,
            topic_id=move.topic_id,
            claim_id=move.claim_id,
            reason=move.reason,
        )
        self._moves.add(saved)
        return saved

    def add_turn(
        self,
        speaker: Literal["interviewer", "user"],
        text: str,
        started: datetime,
        ended: datetime,
        interrupted_at: int | None = None,
    ) -> Turn:
        """Save what was said, once it is complete or interrupted."""
        turn = Turn(
            number=len(self._turns.saved) + 1,
            speaker=speaker,
            text=text,
            started=started,
            ended=ended,
            interrupted_at=interrupted_at,
        )
        self._turns.add(turn)
        return turn


class _Lines[Line: (Turn, SavedMove)]:
    """A file with one JSON object on each line, which only grows."""

    def __init__(self, file: Path, kind: type[Line]) -> None:
        self._file = file
        self._size = 0  # of the complete lines, in bytes
        self.saved: list[Line] = []
        self._read(kind)

    def _read(self, kind: type[Line]) -> None:
        try:
            data = self._file.read_bytes()
        except OSError as error:
            raise _load_error(self._file, f"cannot read it: {error.strerror}") from error
        # The app ended while it wrote a line that has no end, so nobody was told it was saved.
        self._size = data.rfind(b"\n") + 1
        if self._size < len(data):
            log_event(logging.WARNING, "interview.unfinished_line", file=self._file)
        for number, line in enumerate(data[: self._size].split(b"\n")[:-1], start=1):
            try:
                entry = kind.model_validate_json(line)
            except ValidationError as error:
                raise _load_error(
                    self._file, f"line {number} is damaged:{explain(error)}"
                ) from error
            if entry.number != number:
                raise _load_error(self._file, f"line {number} has the number {entry.number}")
            self.saved.append(entry)

    def add(self, entry: Line) -> None:
        start = time.perf_counter()
        line = entry.model_dump_json().encode() + b"\n"
        try:
            with self._file.open("r+b") as file:
                # Normally the end. If not, what follows is of a line that could not be saved.
                file.seek(self._size)
                file.truncate()
                _write(file, line)
        except OSError as error:
            log_event(logging.ERROR, "interview.save_failed", file=self._file, error=error.strerror)
            raise InterviewError(f"cannot write {self._file}: {error.strerror}") from error
        self._size += len(line)
        self.saved.append(entry)
        log_event(
            logging.INFO,
            "interview.saved",
            file=self._file,
            number=entry.number,
            seconds=round(time.perf_counter() - start, 3),
        )


def create_interview(
    settings: Settings,
    models: ModelConfig,
    content: str,
    prompts: str,
    expected_questions: int,
    *,
    seed: int | None = None,
    snapshot: ScoringSnapshot = DEFAULT_SNAPSHOT,
) -> Interview:
    """Make the folder of a new interview about the content of this workspace.

    ``TreeError``: its topic tree cannot be used, or is still to be looked over by the user.
    """
    view = read_tree(settings.content_dir, content)
    if view.problems:
        listed = "".join(f"\n  {problem}" for problem in view.problems)
        raise TreeError(f"The topic tree of {content} must be corrected first:{listed}")
    if view.tree.needs_review:
        raise TreeError(
            f"The topic tree of {content} is still to be looked over. Do that on the page Topic "
            "tree, say there that you have, and save it"
        )
    # With its shares, so that another default later on does not change this interview's scores.
    tree = view.tree.model_copy(update={"level_shares": view.shares})
    created = datetime.now(UTC)
    info = InterviewInfo(
        created=created,
        content=content,
        # The grader's is added with the grades, because it can change until then.
        models={"interviewer": models.model_for("interviewer")},
        versions={
            "interviewer": __version__,
            "claude-agent-sdk": version("claude-agent-sdk"),
            "python": platform.python_version(),
        },
        prompts=prompts,
        policy=INTERVIEW_POLICY,
        seed=secrets.randbelow(2**32) if seed is None else seed,
        expected_questions=expected_questions,
        snapshot=SavedSnapshot(**asdict(snapshot)),
    )
    # In local time, for the user.
    folder = settings.interviews_dir / f"{created.astimezone():%Y-%m-%d-%H%M%S}-{content}"
    files = {
        TREE_FILE: tree.model_dump_json(indent=2, exclude_none=True) + "\n",
        TRANSCRIPT_FILE: "",
        POLICY_FILE: "",
        INFO_FILE: info.model_dump_json(indent=2) + "\n",  # last: without it, it is no interview
    }
    try:
        settings.interviews_dir.mkdir(parents=True, exist_ok=True)
        folder.mkdir()
        for name, text in files.items():
            with (folder / name).open("xb") as file:
                _write(file, text.encode())
    except OSError as error:
        log_event(logging.ERROR, "interview.create_failed", folder=folder, error=error.strerror)
        raise InterviewError(f"cannot make {folder}: {error.strerror}") from error
    log_event(
        logging.INFO,
        "interview.created",
        folder=folder,
        policy=info.policy,
        seed=info.seed,
        seconds=round((datetime.now(UTC) - created).total_seconds(), 3),
    )
    return load_interview(folder)


def load_interview(folder: Path) -> Interview:
    """Read an interview, to look at it or to go on with it."""
    file = folder / INFO_FILE
    try:
        info = InterviewInfo.model_validate_json(file.read_bytes())
    except OSError as error:
        raise _load_error(file, f"cannot read it: {error.strerror}") from error
    except ValidationError as error:
        raise _load_error(file, f"it does not describe an interview:{explain(error)}") from error
    return Interview(
        folder,
        info,
        load_tree(folder / TREE_FILE),
        _Lines(folder / TRANSCRIPT_FILE, Turn),
        _Lines(folder / POLICY_FILE, SavedMove),
    )


def _write(file: BinaryIO, data: bytes) -> None:
    """Return only when it is on the disk, so that it is also there after a power cut."""
    file.write(data)
    file.flush()
    os.fsync(file.fileno())


def _load_error(file: Path, problem: str) -> InterviewError:
    log_event(logging.ERROR, "interview.load_failed", file=file)
    return InterviewError(f"{file}: {problem}")
