"""The folder of each interview (STORE-1): what was said, what was asked and why, and with what.

``interview.json`` holds the settings, ``topics.json`` the topic tree as it was at the start,
``transcript.jsonl`` a line for each turn, ``policy.jsonl`` a line for each move of the question
policy, and ``end.json`` how it ended. A line that was saved stays, however the app ends, and is
never changed. For a power cut the app does what it can: each line is flushed to the disk, but
Windows gives no way to do that for a new folder.
"""

import logging
import os
import platform
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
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
from interviewer.accuracy import SavedSnapshot, snapshot_with
from interviewer.ask import Step
from interviewer.config import Settings
from interviewer.locks import LockError, one_at_a_time
from interviewer.logs import log_event
from interviewer.model_config import ModelConfig
from interviewer.policy import INTERVIEW_POLICY, Move
from interviewer.score import Grade
from interviewer.summaries import save
from interviewer.tree import TopicTree, TreeError, explain, load_tree
from interviewer.tree_edit import TREE_FILE, read_usable_tree

INFO_FILE = "interview.json"
TRANSCRIPT_FILE = "transcript.jsonl"
POLICY_FILE = "policy.jsonl"
END_FILE = "end.json"
SAVING_LOCK = "saving.lock"  # in the folder of all interviews

# ``app`` only notes that the person stayed silent until the wait was over: "No answer", no text.
Speaker = Literal["interviewer", "user", "app"]

# What a turn is, if it is not an answer, the first question about a claim or a goodbye.
Kind = Step | Literal["Silence prompt", "No answer"]

# Every topic that it could reach is covered, the time is up, the user ended it, or the page was
# closed or the app stopped. ``crash``: the app could not save the end, and the user confirmed later
# that the interview is over.
EndReason = Literal["target", "time", "user", "closed", "crash"]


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
    language: str
    minutes: PositiveInt
    target_accuracy: PositiveInt
    snapshot: SavedSnapshot


class Turn(_Model):
    """One question or answer, or another thing that one of the two said."""

    number: PositiveInt  # from 1, in the order said
    speaker: Speaker
    text: str
    started: AwareDatetime
    ended: AwareDatetime
    # If it was interrupted: how many characters of the text were said by then.
    interrupted_at: NonNegativeInt | None = None
    kind: Kind | None = None
    # If the user broke into the turn before this one while it was spoken: how many characters of
    # its text were spoken by then. The page showed all of that text, so the user could read it:
    # what is graded and checked goes by the text, not by this. It is here because a complete turn
    # is saved before it is spoken.
    previous_cut_at: NonNegativeInt | None = None
    # If the user had an earlier question repeated, and heard more of it than is saved so far: the
    # number of its turn, and how many characters they have heard now. None: all of it.
    repeated_turn: PositiveInt | None = None
    repeated_cut_at: NonNegativeInt | None = None

    @model_validator(mode="after")
    def _within_the_text(self) -> Self:
        if self.interrupted_at is not None and self.interrupted_at > len(self.text):
            raise ValueError("interrupted_at is after the end of the text")
        return self

    @property
    def said(self) -> str:
        """The text without what came after an interruption."""
        return self.text[: self.interrupted_at]

    @property
    def asks_first(self) -> bool:
        """Whether it can be the first question about a claim: complete, and of no other kind."""
        return self.speaker == "interviewer" and self.interrupted_at is None and self.kind is None


class LiveScores(_Model):
    """The provisional grade of an answer, and the scores with it. They only steer (ASK-2)."""

    claim_id: str
    grade: Grade
    mastery: float  # both as they are shown
    accuracy: float


class SavedMove(_Model):
    """The claim that the policy chose to ask about, and why."""

    number: PositiveInt  # from 1
    time: AwareDatetime
    turn: PositiveInt  # the first question from this one on, see ``Turn.asks_first``
    topic_id: str
    claim_id: str
    reason: str
    # After the answer that led to this move. None for the first, and in interviews from before R41.
    live: LiveScores | None = None


class InterviewEnd(_Model):
    """How the interview ended. After a crash there is none until the user confirms that it did."""

    time: AwareDatetime  # when this was saved, so after a crash much later than the last turn
    reason: EndReason
    left_open: str | None  # see ``Interview.left_open``
    # Only if no saved move has them, so that each grade is in the folder once.
    live: LiveScores | None = None
    # Something that was said, or the move after it, could not be saved. The grades cannot show it.
    incomplete: bool = False


class Interview:
    """A saved interview.

    If it is open twice, only one can add to it: the other is refused from then on.
    """

    def __init__(
        self,
        folder: Path,
        info: InterviewInfo,
        tree: TopicTree,
        turns: "_Lines[Turn]",
        moves: "_Lines[SavedMove]",
        end: InterviewEnd | None = None,
    ) -> None:
        self.folder = folder
        self.info = info
        self.tree = tree
        self.end = end
        self._turns = turns
        self._moves = moves

    @property
    def turns(self) -> tuple[Turn, ...]:
        return tuple(self._turns.saved)

    @property
    def moves(self) -> tuple[SavedMove, ...]:
        return tuple(self._moves.saved)

    @property
    def pending_move(self) -> SavedMove | None:
        """The last move, if its question is not saved yet, such as after a crash between the two.

        A question that was interrupted is none. The interviewer must still ask it: the policy
        gives this same move again.
        """
        if not self._moves.saved:
            return None
        last = self._moves.saved[-1]
        turns = self._turns.saved[last.turn - 1 :]
        return None if any(turn.asks_first for turn in turns) else last

    @property
    def left_open(self) -> str | None:
        """The last claim, if the person had no chance to answer: it counts as not asked (GRADE-4).

        So the person has said nothing about it, and no silence was waited out.
        """
        if not self._moves.saved:
            return None
        last = self._moves.saved[-1]
        followed = self._turns.saved[last.turn :]
        return last.claim_id if all(t.speaker == "interviewer" for t in followed) else None

    def finish(
        self, reason: EndReason, live: LiveScores | None = None, incomplete: bool = False
    ) -> InterviewEnd:
        """Save that the interview is over. Nothing can be added after that.

        ``live``: after the last answer that got a grade, also if the last move has it already.
        """
        file = self.folder / END_FILE
        with self._saving():
            if self._moves.saved and self._moves.saved[-1].live == live:
                live = None
            end = InterviewEnd(
                time=datetime.now(UTC),
                reason=reason,
                left_open=self.left_open,
                live=live,
                incomplete=incomplete,
            )
            try:
                save(end.model_dump_json(indent=2), file)
            except OSError as error:
                log_event(logging.ERROR, "interview.save_failed", file=file, error=error.strerror)
                raise InterviewError(f"cannot write {file}: {error.strerror}") from error
        self.end = end
        return end

    def add_move(self, move: Move, live: LiveScores | None = None) -> SavedMove:
        """Save the policy's move, before the turn that asks its question."""
        if self.pending_move:  # else two moves would claim the same question
            raise ValueError("the question of the last move is not saved yet")
        saved = SavedMove(
            number=len(self._moves.saved) + 1,
            time=datetime.now(UTC),
            turn=len(self._turns.saved) + 1,
            topic_id=move.topic_id,
            claim_id=move.claim_id,
            reason=move.reason,
            live=live,
        )
        self._save(self._moves, saved)
        return saved

    def add_turn(
        self,
        speaker: Speaker,
        text: str,
        started: datetime,
        ended: datetime,
        interrupted_at: int | None = None,
        kind: Kind | None = None,
        previous_cut_at: int | None = None,
        repeated_turn: int | None = None,
        repeated_cut_at: int | None = None,
    ) -> Turn:
        """Save what was said, once it is complete or interrupted."""
        if self.pending_move and speaker != "interviewer":
            raise ValueError("the question of the last move must be saved before the answer")
        turn = Turn(
            number=len(self._turns.saved) + 1,
            speaker=speaker,
            text=text,
            started=started,
            ended=ended,
            interrupted_at=interrupted_at,
            kind=kind,
            previous_cut_at=previous_cut_at,
            repeated_turn=repeated_turn,
            repeated_cut_at=repeated_cut_at,
        )
        self._save(self._turns, turn)
        return turn

    def _save[Line: (Turn, SavedMove)](self, lines: "_Lines[Line]", entry: Line) -> None:
        with self._saving():
            lines.add(entry)

    @contextmanager
    def _saving(self) -> Iterator[None]:
        """While nobody else saves, and with the files as this object knows them."""
        if self.end:
            raise ValueError("the interview is over")
        try:
            with one_at_a_time(self.folder.parent / SAVING_LOCK):
                if (self.folder / END_FILE).exists():
                    log_event(logging.ERROR, "interview.save_refused", file=END_FILE)
                    raise InterviewError(
                        f"The interview in {self.folder} was ended somewhere else, so nothing more "
                        "is saved from here"
                    )
                # Both, because a move names a turn.
                self._turns.check()
                self._moves.check()
                self._turns.clean()
                self._moves.clean()
                yield
        except LockError as error:
            raise InterviewError(str(error)) from error


class _Lines[Line: (Turn, SavedMove)]:
    """A file with one JSON object on each line, which only grows."""

    def __init__(self, file: Path, kind: type[Line]) -> None:
        self._file = file
        self.saved: list[Line] = []
        self._failed = b""  # the last line that could not be saved
        data = self._bytes()
        # The app ended while it wrote a line that has no end, so nobody was told it was saved.
        self._complete = data[: data.rfind(b"\n") + 1]
        if self._complete != data:
            log_event(logging.WARNING, "interview.unfinished_line", file=self._file)
        for number, line in enumerate(self._complete.split(b"\n")[:-1], start=1):
            try:
                entry = kind.model_validate_json(line)
            except ValidationError as error:
                raise _load_error(
                    self._file, f"line {number} is damaged:{explain(error)}"
                ) from error
            if entry.number != number:
                raise _load_error(self._file, f"line {number} has the number {entry.number}")
            self.saved.append(entry)

    def _bytes(self) -> bytes:
        try:
            return self._file.read_bytes()
        except OSError as error:
            raise _load_error(self._file, f"cannot read it: {error.strerror}") from error

    def check(self) -> None:
        """Refuse a file with lines that this object does not know, so that none is lost."""
        data = self._bytes()
        rest = data.removeprefix(self._complete)
        known = data.startswith(self._complete) and (b"\n" not in rest or rest == self._failed)
        if not known:
            log_event(logging.ERROR, "interview.save_refused", file=self._file)
            raise InterviewError(
                f"{self._file} was changed somewhere else, such as in another tab, so nothing "
                "more is saved from here. Open the interview again"
            )

    def clean(self) -> None:
        """Take out what a save that failed has left, also a complete line. ``check`` it first."""
        try:
            if self._file.stat().st_size > len(self._complete):
                with self._file.open("r+b") as file:
                    file.truncate(len(self._complete))
                    os.fsync(file.fileno())
        except OSError as error:
            raise self._save_error(error) from error

    def add(self, entry: Line) -> None:
        start = time.perf_counter()
        line = entry.model_dump_json().encode() + b"\n"
        try:
            with self._file.open("ab") as file:
                _write(file, line)
        except OSError as error:
            self._failed = line
            raise self._save_error(error) from error
        self._complete += line
        self.saved.append(entry)
        log_event(
            logging.INFO,
            "interview.saved",
            file=self._file,
            number=entry.number,
            seconds=round(time.perf_counter() - start, 3),
        )

    def _save_error(self, error: OSError) -> InterviewError:
        log_event(logging.ERROR, "interview.save_failed", file=self._file, error=error.strerror)
        return InterviewError(f"cannot write {self._file}: {error.strerror}")


def create_interview(
    settings: Settings,
    models: ModelConfig,
    content: str,
    prompts: str,
    expected_questions: int,
    *,
    seed: int | None = None,
    made_up_in: Path | None = None,
) -> Interview:
    """Make the folder of a new interview about the content of this workspace.

    ``TreeError``: its topic tree cannot be used, or is still to be looked over by the user.
    ``made_up_in``: the folder for interviews with made up candidates, which are kept apart from
    the user's. For those it does not matter whether the tree was looked over.
    """
    view = read_usable_tree(settings.content_dir, content)
    if view.tree.needs_review and not made_up_in:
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
        language=settings.language,
        minutes=settings.interview_minutes,
        target_accuracy=settings.target_accuracy,
        snapshot=SavedSnapshot(**asdict(snapshot_with(settings.accuracy_margin))),
    )
    # In local time, for the user.
    interviews_dir = made_up_in or settings.interviews_dir
    folder = interviews_dir / f"{created.astimezone():%Y-%m-%d-%H%M%S}-{content}"
    files = {
        TREE_FILE: tree.model_dump_json(indent=2, exclude_none=True) + "\n",
        TRANSCRIPT_FILE: "",
        POLICY_FILE: "",
        INFO_FILE: info.model_dump_json(indent=2) + "\n",  # last: without it, it is no interview
    }
    try:
        interviews_dir.mkdir(parents=True, exist_ok=True)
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


def load_info(folder: Path) -> InterviewInfo:
    return _read(folder / INFO_FILE, InterviewInfo, "it does not describe an interview")


def load_interview(folder: Path) -> Interview:
    """Read an interview, to look at it or to go on with it."""
    info = load_info(folder)
    tree = load_tree(folder / TREE_FILE)
    turns = _Lines(folder / TRANSCRIPT_FILE, Turn)
    moves = _Lines(folder / POLICY_FILE, SavedMove)
    # Only the question of the last move can be missing.
    if moves.saved and moves.saved[-1].turn > len(turns.saved) + 1:
        raise _load_error(folder / TRANSCRIPT_FILE, "turns that the policy log names are missing")
    end = None
    if (folder / END_FILE).exists():
        end = _read(folder / END_FILE, InterviewEnd, "it does not say how the interview ended")
    return Interview(folder, info, tree, turns, moves, end)


def _read[Saved: (InterviewInfo, InterviewEnd)](
    file: Path, kind: type[Saved], problem: str
) -> Saved:
    try:
        return kind.model_validate_json(file.read_bytes())
    except OSError as error:
        raise _load_error(file, f"cannot read it: {error.strerror}") from error
    except ValidationError as error:
        raise _load_error(file, f"{problem}:{explain(error)}") from error


def _write(file: BinaryIO, data: bytes) -> None:
    """Return only when the system says that it is on the disk."""
    file.write(data)
    file.flush()
    os.fsync(file.fileno())


def _load_error(file: Path, problem: str) -> InterviewError:
    log_event(logging.ERROR, "interview.load_failed", file=file)
    return InterviewError(f"{file}: {problem}")
