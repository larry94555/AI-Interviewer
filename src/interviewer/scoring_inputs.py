"""The final grades of an interview, as the scoring gate gets them (GRADE-4).

``scoring_inputs.jsonl`` has a record for each run of the grader and each claim that was asked, and
``grading.json`` what they were made with. Both are in the folder of the interview.
"""

import json
import logging
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    PositiveInt,
    PrivateAttr,
    ValidationError,
    field_validator,
)

from interviewer.accuracy import ScoringSnapshot
from interviewer.interview_store import Interview, InterviewError, InterviewInfo, SavedMove, Turn
from interviewer.locks import LockError, one_at_a_time
from interviewer.logs import log_event
from interviewer.score import Grade
from interviewer.summaries import save
from interviewer.tree import explain

INPUTS_FILE = "scoring_inputs.jsonl"
GRADING_FILE = "grading.json"
GRADING_LOCK = "grading.lock"  # in the folder of all interviews


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Evidence(_Model):
    """Words of the person that show why the grade is right: ``text[start:end]`` of the turn."""

    turn: int
    start: int
    end: int
    quote: str


class ScoringInput(_Model):
    """The grade that one run gave one claim. Whether it is right in itself, the gate checks."""

    interview: str  # the name of its folder
    move: int  # the number of the policy's move that chose the claim
    topic_id: str
    claim_id: str
    question_turn: int
    answer_turns: tuple[int, ...]  # all that the person said about it; empty if nothing
    run: int  # from 1
    grade: Grade
    evidence: tuple[Evidence, ...]


class StatedScores(_Model):
    """The scores that the grader believes follow from its grades: only for a cross check."""

    working: str
    mastery: float
    accuracy: float

    # Not as limits of the fields, because Claude gets those as the form of its answer.
    @field_validator("mastery", "accuracy")
    @classmethod
    def _is_a_score(cls, value: float) -> float:
        if not 0 <= value <= 100:  # also refuses nan
            raise ValueError("must be from 0 to 100")
        return value


class Leak(_Model):
    """Words of the interviewer that gave a claim away before the exchange about it was over."""

    claim_id: str
    turn: int
    quote: str


class Grading(_Model):
    """What the grades were made with."""

    model: str
    prompts: str  # the version of the grader's prompts
    runs: PositiveInt
    turns: int  # of the transcript, by then: more can follow if the interview still went on
    sources: bool  # whether Claude had the lines of the content, or only the statements
    version: str  # of the app
    started: AwareDatetime
    ended: AwareDatetime | None = None  # None: not finished
    stated: StatedScores | None = None  # None also if no claim was asked
    regraded: AwareDatetime | None = None  # when records that the gate rejected were taken out
    leaks: tuple[Leak, ...] | None = None  # None: not checked, such as after an error of that call
    # Not in the file: why the leaks there could not be read, so that they are None here.
    _leaks_damage: str | None = PrivateAttr(default=None)

    @property
    def leaks_damage(self) -> str | None:
        return self._leaks_damage

    def goes_on(self, other: "Grading") -> bool:
        """Whether the grades of the other one can be used together with those of this one."""
        fields = {"model", "prompts", "runs", "turns", "sources"}
        return self.model_dump(include=fields) == other.model_dump(include=fields)


@dataclass(frozen=True)
class AskedClaim:
    move: SavedMove
    question: Turn
    turns: tuple[Turn, ...]  # all from the question up to the next move

    @property
    def answers(self) -> tuple[Turn, ...]:
        return tuple(turn for turn in self.turns if turn.speaker == "user")

    @property
    def over(self) -> int:
        """The person's last turn, or that of the last silence: a later leak helped with nothing."""
        ends = [turn.number for turn in self.turns if turn.speaker != "interviewer"]
        return ends[-1] if ends else self.turns[-1].number + 1


def asked_claims(interview: Interview) -> list[AskedClaim]:
    """Every claim that was asked, with what was said about it, without one left open (GRADE-4)."""
    turns, moves = interview.turns, interview.moves
    # The person says nothing between a move and its question, so the move ends the claim before.
    ends = [move.turn for move in moves[1:]] + [len(turns) + 1]
    asked = []
    for move, end in zip(moves, ends, strict=False):  # without a move there is an end too many
        # By the move, not the claim: only the last one can be left open.
        if move is not moves[-1] or interview.left_open is None:
            question = _question(move, turns[move.turn - 1 : end - 1])
            asked.append(AskedClaim(move, question, turns[question.number - 1 : end - 1]))
    return asked


def leak_problem(interview: Interview, claims: Iterable[AskedClaim], leak: Leak) -> str | None:
    """Why this cannot be a leak, without what was said. None: the words are where it says.

    ``claims``: ``asked_claims`` of the interview.
    """
    over = {claim.move.claim_id: claim.over for claim in claims}
    if leak.claim_id not in over:
        return f"there is no statement {leak.claim_id}"
    texts = {turn.number: turn.said for turn in interview.turns if turn.speaker == "interviewer"}
    if leak.turn not in texts:
        return f"turn {leak.turn} is not one of the interviewer's"
    if leak.turn >= over[leak.claim_id]:
        return f"turn {leak.turn} is after all that the person said about {leak.claim_id}"
    if not leak.quote.strip() or leak.quote not in texts[leak.turn]:
        return f"its words are not in turn {leak.turn} like that"
    return None


def stored_leaks_problem(
    interview: Interview, claims: Sequence[AskedClaim], leaks: Iterable[Leak]
) -> str | None:
    """Why the leaks in grading.json cannot be used, such as after the transcript was changed."""
    for number, leak in enumerate(leaks, start=1):
        if problem := leak_problem(interview, claims, leak):
            return f"leak {number}: {problem}"
    return None


def _question(move: SavedMove, turns: tuple[Turn, ...]) -> Turn:
    """The first question about its claim, never a later one, such as a rephrase.

    ``turns``: only those of the move, so that it never gets the question of the next one.
    """
    for turn in turns:
        if turn.asks_first:
            return turn
    raise InterviewError(f"The transcript has no question for move {move.number} of the policy log")


def scoring_snapshot(folder: Path, info: InterviewInfo) -> ScoringSnapshot:
    """What the interview is scored with, which stays as it was at its start."""
    try:
        return ScoringSnapshot(**info.snapshot.model_dump())
    except ValueError as error:
        raise InterviewError(f"This version of the app cannot score {folder}: {error}") from error


def load_grading(folder: Path) -> Grading | None:
    """None if the interview was never graded."""
    file = folder / GRADING_FILE
    if not file.exists():
        return None
    try:
        data = file.read_bytes()
    except OSError as error:
        raise _load_error(file, f"cannot read it: {error.strerror}") from error
    try:
        return Grading.model_validate_json(data)
    except ValidationError as error:
        if any(problem["loc"][:1] != ("leaks",) for problem in error.errors()):
            raise _load_error(file, f"it is damaged:{explain(error)}") from error
        # The grades do not need the leaks, so only those are not used.
        rest = {name: value for name, value in json.loads(data).items() if name != "leaks"}
        grading = Grading.model_validate_json(json.dumps(rest))
        grading._leaks_damage = f"it is damaged:{explain(error)}"
        return grading


def load_inputs(folder: Path) -> list[ScoringInput]:
    try:
        return [
            ScoringInput.model_validate_json(line)
            for line in read_inputs(folder).split(b"\n")
            if line.strip()
        ]
    except ValidationError as error:
        raise _load_error(folder / INPUTS_FILE, f"it is damaged:{explain(error)}") from error


def read_inputs(folder: Path) -> bytes:
    """The records as they are in the file, for the gate, which names each damaged one."""
    file = folder / INPUTS_FILE
    try:
        return file.read_bytes()
    except OSError as error:
        raise _load_error(file, f"cannot read it: {error.strerror}") from error


@contextmanager
def one_grading(folder: Path) -> Iterator[None]:
    """While nobody else changes the grades of an interview, or saves scores from them.

    ``folder``: of an interview, else a lock file could be made beside any folder.
    """
    try:
        with one_at_a_time(folder.parent / GRADING_LOCK):
            yield
    except LockError as error:
        raise InterviewError(f"Another interview is being graded. Try again later ({error})") from (
            error
        )


def keep_inputs(folder: Path, data: bytes, now: datetime) -> Path:
    """Save the records as they were, damaged ones too, before some are taken out (GATE-S8)."""
    file = folder / INPUTS_FILE
    copy = file.with_name(f"{file.stem}-{now:%Y%m%d-%H%M%S}{file.suffix}")
    try:
        copy.write_bytes(data)
    except OSError as error:
        raise _save_error(copy, error) from error
    return copy


def save_inputs(folder: Path, inputs: Iterable[ScoringInput]) -> None:
    """In the order of the interview, whichever was graded first."""
    ordered = sorted(inputs, key=lambda entry: (entry.move, entry.run))
    _save(folder / INPUTS_FILE, "\n".join(entry.model_dump_json() for entry in ordered))


def save_grading(folder: Path, grading: Grading) -> None:
    _save(folder / GRADING_FILE, grading.model_dump_json(indent=2))


def _save(file: Path, text: str) -> None:
    try:
        save(text, file)
    except OSError as error:
        raise _save_error(file, error) from error


def _save_error(file: Path, error: OSError) -> InterviewError:
    log_event(logging.ERROR, "grade.save_failed", file=file, error=error.strerror)
    return InterviewError(f"cannot write {file}: {error.strerror}")


def _load_error(file: Path, problem: str) -> InterviewError:
    log_event(logging.ERROR, "grade.load_failed", file=file)
    return InterviewError(
        f"{file}: {problem}\nTo grade the interview again, move {INPUTS_FILE} and {GRADING_FILE} "
        "to another folder"
    )
