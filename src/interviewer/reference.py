"""The Tier 1 reference (EVAL-2): the real grader's grade of every claim beside the right one.

A candidate whose knowledge is known answers about each claim (see ``tier1``), and the final grader
grades each answer once, as after an interview. Each result is saved at once, so a run that stops
can go on later.
"""

import hashlib
import logging
import time
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from interviewer import ask, grader, tier1
from interviewer.ask import claim_sources
from interviewer.grader import grade_answers, open_grader
from interviewer.harness import HarnessError
from interviewer.interview_store import Turn
from interviewer.jobs import work_through
from interviewer.locks import LockError, one_at_a_time
from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelSession
from interviewer.model_config import ModelConfig
from interviewer.score import Grade
from interviewer.summaries import save
from interviewer.tier1 import (
    RIGHT_GRADE,
    TRIES,
    Answerer,
    Assignment,
    ControlledAnswer,
    Kind,
    assign,
    if_nothing_skipped,
    open_answerer,
)
from interviewer.tree import TopicTree, explain
from interviewer.tree_edit import read_usable_tree

FOLDER = "tier1"  # in the workspace
SIDE_BY_SIDE = 3  # each has four sessions: the question, the answer, its check and the grade
BATCH = 10  # claims in one session, so that it does not get longer than in an interview


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class MadeWith(_Model):
    """Grades that were made with something else do not belong in the same reference."""

    tree: str  # its version
    profile: str
    seed: int
    models: dict[str, str]  # by role
    prompts: dict[str, str]  # their versions, by role


class Entry(_Model):
    claim_id: str
    topic_id: str
    claim: str
    truth: Grade  # this and the next two: see ``Assignment``
    kind: Kind
    evaded: bool
    right_grade: Grade  # for an answer of this kind
    grade: Grade | None  # of the real grader. None: dropped, as no answer passed the check
    question: str
    answer: str
    quotes: tuple[str, ...]  # the words that the grader gives as the reason
    refused: tuple[str, ...]  # what the check found wrong in each try

    @model_validator(mode="after")
    def _fits_together(self) -> Self:
        if self.right_grade != RIGHT_GRADE[self.kind]:
            raise ValueError("right_grade does not follow from kind")
        dropped = len(self.refused) >= TRIES
        if dropped != (self.grade is None) or dropped != (not self.quotes):
            raise ValueError("a claim has a grade and quotes unless every try was refused")
        if any(quote not in self.answer for quote in self.quotes):
            raise ValueError("a quote is not in the answer")
        return self


class Reference(_Model):
    made_with: MadeWith
    claims: int  # in the whole tree
    complete: bool  # whether every claim has a grade, in both lists
    entries: tuple[Entry, ...]  # in the order of the tree
    # Skipped claims once more, as the candidate would answer if they did not skip them: these
    # grades in place of those above give the score if nothing were skipped (EVAL-3).
    if_answered: tuple[Entry, ...]


def tree_version(tree: TopicTree) -> str:
    # Looking the tree over (``needs_review``) changes nothing that Claude gets.
    same = tree.model_copy(update={"needs_review": False}).model_dump_json()
    return hashlib.sha256(same.encode()).hexdigest()


def what_with(models: ModelConfig, tree: TopicTree, profile: str, seed: int) -> MadeWith:
    return MadeWith(
        tree=tree_version(tree),
        profile=profile,
        seed=seed,
        models={role: models.model_for(role) for role in (ask.ROLE, tier1.ROLE, grader.ROLE)},
        prompts={
            ask.ROLE: ask.PROMPTS_VERSION,
            tier1.ROLE: tier1.PROMPTS_VERSION,
            grader.ROLE: grader.PROMPTS_VERSION,
        },
    )


def as_turns(question: str, answer: str) -> tuple[Turn, ...]:
    """One question and its answer, as the grader gets them after an interview."""
    now = datetime.now(UTC)
    return (
        Turn(number=1, speaker="interviewer", text=question, started=now, ended=now),
        Turn(number=2, speaker="user", text=answer, started=now, ended=now),
    )


async def make_reference(
    client: ModelClient,
    models: ModelConfig,
    workspace: Path,
    profile: str,
    seed: int,
    claims: int | None = None,
    only: Collection[tuple[str, Kind]] | None = None,
) -> tuple[Path, Reference]:
    """Answer and grade every claim that has no grade yet, or only this many random claims.

    ``only``: no other answers than these, each a claim and how it is answered.
    """
    folder = workspace.resolve()
    tree = read_usable_tree(folder.parent, folder.name).tree
    sources = claim_sources(folder, tree)
    made_with = what_with(models, tree, profile, seed)
    file = folder / FOLDER / f"{profile}-{seed}.json"
    everything = assign(tree, profile, seed, len(sources))
    picked = assign(tree, profile, seed, claims or len(sources))
    try:
        file.parent.mkdir(exist_ok=True)
        with one_at_a_time(file.with_suffix(".lock")):
            run = _Run(client, tree, sources, file, made_with, everything)
            wanted = picked + if_nothing_skipped(picked)
            if only is not None:
                wanted = [a for a in wanted if (a.claim.id, a.kind) in only]
            missing = [a for a in wanted if not run.has_grade(a)]
            count = len({a.claim.id for a in wanted})
            print(f"Claims: {count} of {len(sources)}, answers to do: {len(missing)}")
            if missing:
                fewest, most = 4 * len(missing), (3 * TRIES + 1) * len(missing)
                print(f"Claude calls that follow: {fewest} to {most}, more if one is unusable")
                for role, model in made_with.models.items():
                    print(f"  {role}: {model}")
                await run.go_through(missing)
            return file, run.reference()
    except LockError as error:
        raise HarnessError(f"Another run makes this reference. Try later ({error})") from error
    except OSError as error:
        raise HarnessError(f"cannot use {file}: {error.strerror}") from error


class _Run:
    def __init__(
        self,
        client: ModelClient,
        tree: TopicTree,
        sources: Mapping[str, str],
        file: Path,
        made_with: MadeWith,
        everything: Sequence[Assignment],
    ) -> None:
        self._client = client
        self._tree = tree
        self._sources = sources
        self._file = file
        self._made_with = made_with
        self._asked = everything
        self._if_answered = if_nothing_skipped(everything)
        self._entries: dict[tuple[str, Kind], Entry] = {}
        self._load()

    def has_grade(self, assignment: Assignment) -> bool:
        entry = self._entries.get((assignment.claim.id, assignment.kind))
        return entry is not None and entry.grade is not None

    def reference(self) -> Reference:
        def entries(assignments: Sequence[Assignment]) -> tuple[Entry, ...]:
            keys = [(a.claim.id, a.kind) for a in assignments]
            return tuple(self._entries[key] for key in keys if key in self._entries)

        return Reference(
            made_with=self._made_with,
            claims=len(self._asked),
            complete=all(map(self.has_grade, [*self._asked, *self._if_answered])),
            entries=entries(self._asked),
            if_answered=entries(self._if_answered),
        )

    async def go_through(self, missing: Sequence[Assignment]) -> None:
        start = time.perf_counter()
        self._to_do, self._done = len(missing), 0
        log_event(logging.INFO, "tier1.reference.start", file=self._file, answers=len(missing))
        batches = [missing[first : first + BATCH] for first in range(0, len(missing), BATCH)]
        finished = False
        try:
            await work_through([partial(self._work, batch) for batch in batches], SIDE_BY_SIDE)
            finished = True
        finally:
            log_event(
                logging.INFO if finished else logging.ERROR,
                "tier1.reference.end",
                answers=self._done,
                seconds=round(time.perf_counter() - start, 3),
                finished=finished,
            )
            if not finished:
                print(
                    "Not finished. What is done is saved: run the same command for the rest.",
                    flush=True,
                )

    async def _work(self, batch: Sequence[Assignment]) -> None:
        async with (
            open_answerer(self._client, self._tree, self._sources) as answerer,
            open_grader(self._client) as session,
        ):
            for assignment in batch:
                await self._answer_and_grade(answerer, session, assignment)

    async def _answer_and_grade(
        self, answerer: Answerer, session: ModelSession, assignment: Assignment
    ) -> None:
        given = await answerer.answer(assignment)
        grade: Grade | None = None
        quotes: tuple[str, ...] = ()
        if given.matches:
            grade, quotes = await self._grade(session, given)
        claim = assignment.claim
        right = RIGHT_GRADE[assignment.kind]
        self._entries[claim.id, assignment.kind] = Entry(
            claim_id=claim.id,
            topic_id=assignment.topic_id,
            claim=claim.text,
            truth=assignment.truth,
            kind=assignment.kind,
            evaded=assignment.evaded,
            right_grade=right,
            grade=grade,
            question=given.question,
            answer=given.answer,
            quotes=quotes,
            refused=given.refused,
        )
        save(self.reference().model_dump_json(indent=2), self._file)
        self._done += 1
        result = f"graded {grade}" if grade else "dropped, no answer passed the check"
        print(
            f"{self._done} of {self._to_do}. Claim {claim.id}: right is {right}, {result}",
            flush=True,
        )

    async def _grade(
        self, session: ModelSession, given: ControlledAnswer
    ) -> tuple[Grade, tuple[str, ...]]:
        """What the real grader says. Like after an interview, it is not told what is right."""
        start = time.perf_counter()
        claim = given.assignment.claim
        turns = as_turns(given.question, given.answer)
        retries = 0

        def retry(_: int) -> None:
            nonlocal retries
            retries += 1

        grade: Grade | None = None
        try:
            source = self._sources[claim.id]
            grade, evidence = await grade_answers(
                session, claim.id, claim.text, source, turns, retry
            )
            return grade, tuple(found.quote for found in evidence)
        finally:
            log_event(
                logging.INFO if grade else logging.ERROR,
                "tier1.grade",
                claim=claim.id,
                kind=given.assignment.kind,
                grade=grade,
                retries=retries,
                seconds=round(time.perf_counter() - start, 3),
            )

    def _load(self) -> None:
        """What earlier runs saved. It cost many calls, so what cannot be used is not replaced."""
        try:
            saved = Reference.model_validate_json(self._file.read_bytes())
        except FileNotFoundError:
            return
        except ValidationError as error:
            raise self._damaged(explain(error)) from error
        entries = saved.entries + saved.if_answered
        assigned = {
            (a.claim.id, a.topic_id, a.claim.text, a.truth, a.kind, a.evaded)
            for a in [*self._asked, *self._if_answered]
        }
        same = assigned.issuperset(
            (e.claim_id, e.topic_id, e.claim, e.truth, e.kind, e.evaded) for e in entries
        )
        if saved.made_with != self._made_with or not same:
            raise HarnessError(
                f"{self._file} was made with another topic tree, model or version of the prompts. "
                "Move it away to make a new one"
            )
        self._entries = {(entry.claim_id, entry.kind): entry for entry in entries}
        # Not so if one is there twice or in the wrong list, or if the numbers do not fit.
        if self.reference() != saved:
            raise self._damaged(" its parts do not fit together")

    def _damaged(self, problem: str) -> HarnessError:
        return HarnessError(f"{self._file} is damaged:{problem}\nMove it away to make a new one")
