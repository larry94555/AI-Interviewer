"""Tier 1 interviews (EVAL-3): a whole interview with a candidate whose knowledge is known.

The same interviewer, policy, grader and scoring gate as in the app, with Claude in place of the
person. The Mastery Score is then compared with the one if every claim of the topics that were
reached had been asked (M*): the claims that were not asked get their grades from the Tier 1
reference. What is done is saved, so a run that stops after the interview can go on later.
"""

import asyncio
import logging
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from interviewer import ask
from interviewer.accuracy import SavedSnapshot, ScoringSnapshot, snapshot_with
from interviewer.ask import SILENCE_SECONDS, claim_sources
from interviewer.config import Settings
from interviewer.controller import LiveInterview
from interviewer.final_scores import FinalScores
from interviewer.grader import NotRegraded
from interviewer.harness import HarnessError, RunResult, measure
from interviewer.interview_store import Interview, create_interview, load_interview
from interviewer.locks import LockError, one_at_a_time, when_free
from interviewer.logs import log_event
from interviewer.model import ModelClient
from interviewer.model_config import ModelConfig
from interviewer.pipeline import grade_and_score
from interviewer.policy import INTERVIEW_POLICY
from interviewer.protocol import Error, ServerMessage, State
from interviewer.reference import FOLDER, MadeWith, Reference, make_reference, what_with
from interviewer.score import Grade
from interviewer.simulate import SimulatedCandidate
from interviewer.summaries import marked, save
from interviewer.tier1 import (
    TRIES,
    Assignment,
    Candidate,
    about,
    another,
    assign,
    how,
    if_nothing_skipped,
    open_candidate,
)
from interviewer.tree import explain
from interviewer.tree_edit import read_usable_tree

INTERVIEWS = "interviews"  # in ``FOLDER`` of the workspace

# Change it with any change to what Claude is told below.
PROMPTS_VERSION = "tier1-interview-1"
PROMPTS = "tier1_interview"  # its name beside the roles in ``MadeWith``


# Change it with any change to how an interview is held or measured here.
METHOD = "tier1-1"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Setup(_Model):
    """What decides the questions and the scores, beside the tree. A later version of the app can
    have other defaults."""

    method: str
    policy: str
    target_accuracy: int
    level_shares: tuple[float, ...]  # those of the tree, or else the default
    snapshot: SavedSnapshot


class SavedInterview(_Model):
    """An interview that reached its end, and what came of it."""

    made_with: MadeWith
    setup: Setup
    questions: int  # the most claims to ask about
    folder: str  # with the files of the interview, beside this one
    # The claims asked whose last answer did not pass the check, so it may show something else than
    # the candidate knows. It was given all the same: a person answers something too.
    misread: tuple[str, ...]
    # The claims for which no answer passed the check, so that the right grade stands in for the
    # grader's in M*.
    assumed: tuple[str, ...] = ()
    # The claims asked with a question that gives the answer away or does not test the claim, as the
    # check says. The real interviewer asked it, so it stays.
    unfair: tuple[str, ...] = ()
    result: RunResult | None = None  # None: not graded and measured yet

    @property
    def verified(self) -> bool:
        """Whether every answer showed what the candidate knows, and every grade is a real one.

        If not, the result says something, but must not count for the targets.
        """
        return not (self.misread or self.assumed or self.unfair)


@dataclass(frozen=True)
class Comparable:
    """All interviews about the same content that can be compared with one, that one too."""

    verified: tuple[RunResult, ...]
    others: tuple[RunResult, ...]  # see ``SavedInterview.verified``
    left_out: int  # with the same number of questions, but not finished or made with something else


async def run_interview(
    client: ModelClient,
    models: ModelConfig,
    settings: Settings,
    workspace: Path,
    profile: str,
    seed: int,
    questions: int,
) -> tuple[Path, SavedInterview]:
    """Interview this candidate, grade and score it, and measure how good the score is.

    Gives the folder of all such interviews too, for ``comparable``.
    """
    workspace = workspace.resolve()
    if workspace.parent != settings.content_dir.resolve():  # where the grader looks for it
        raise HarnessError(f"{workspace} is not a workspace in {settings.content_dir}")
    folder = workspace / FOLDER / INTERVIEWS
    file = folder / f"{profile}-{seed}-{questions}.json"
    # As the app is by default, so that all can be compared. The questions are counted instead of
    # the minutes, because Claude answers faster than a person types.
    settings = replace(
        settings,
        language=Settings.language,
        interview_minutes=240,
        target_accuracy=Settings.target_accuracy,
        accuracy_margin=Settings.accuracy_margin,
    )
    made_with, setup = _what_with(models, settings, workspace, profile, seed)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with one_at_a_time(file.with_suffix(".lock")):
            saved = _load(file)
            if saved and (saved.made_with, saved.setup) != (made_with, setup):
                raise HarnessError(
                    f"{file} was made with another topic tree, model, version of the prompts, "
                    "question policy or settings of the scores. Move it away to make a new one"
                )
            if saved is None:
                saved = await _interview(
                    client, models, settings, workspace, made_with, setup, questions
                )
                save(saved.model_dump_json(indent=2), file)
            if saved.result is None:
                saved = await _measured(
                    client, models, settings, workspace, folder / saved.folder, saved
                )
                save(saved.model_dump_json(indent=2), file)
    except LockError as error:
        raise HarnessError(f"Another run does this interview. Try later ({error})") from error
    except OSError as error:
        raise HarnessError(f"cannot use {file}: {error.strerror}") from error
    return folder, saved


def _what_with(
    models: ModelConfig, settings: Settings, workspace: Path, profile: str, seed: int
) -> tuple[MadeWith, Setup]:
    view = read_usable_tree(workspace.parent, workspace.name)
    made_with = what_with(models, view.tree, profile, seed)
    prompts = {**made_with.prompts, PROMPTS: PROMPTS_VERSION}
    # As ``create_interview`` has them.
    setup = Setup(
        method=METHOD,
        policy=INTERVIEW_POLICY,
        target_accuracy=settings.target_accuracy,
        level_shares=view.shares,
        snapshot=SavedSnapshot(**asdict(snapshot_with(settings.accuracy_margin))),
    )
    return made_with.model_copy(update={"prompts": prompts}), setup


def _load(file: Path) -> SavedInterview | None:
    try:
        return SavedInterview.model_validate_json(when_free(file.read_bytes))
    except FileNotFoundError:
        return None
    except ValidationError as error:
        raise HarnessError(
            f"{file} is damaged:{explain(error)}\nMove it away to make a new one"
        ) from error


def comparable(folder: Path, saved: SavedInterview) -> Comparable:
    """The results as they are now: another run can add its own at any time."""

    def key(interview: SavedInterview) -> tuple[MadeWith, Setup]:
        anybody = interview.made_with.model_copy(update={"profile": "", "seed": 0})
        return anybody, interview.setup

    verified: list[RunResult] = []
    others: list[RunResult] = []
    left_out = 0
    for file in sorted(folder.glob(f"*-{saved.questions}.json")):
        other = None
        with suppress(HarnessError):  # it does not matter for this interview
            other = _load(file)
        if other and other.result and key(other) == key(saved):
            (verified if other.verified else others).append(other.result)
        else:
            left_out += 1
    return Comparable(tuple(verified), tuple(others), left_out)


async def _interview(
    client: ModelClient,
    models: ModelConfig,
    settings: Settings,
    workspace: Path,
    made_with: MadeWith,
    setup: Setup,
    questions: int,
) -> SavedInterview:
    interview = create_interview(
        settings,
        models,
        workspace.name,
        ask.PROMPTS_VERSION,
        questions,
        seed=made_with.seed,
        made_up_in=workspace / FOLDER / INTERVIEWS,
    )
    sources = claim_sources(workspace, interview.tree)
    everything = assign(interview.tree, made_with.profile, made_with.seed, len(sources))
    print(f"The interview, up to {questions} questions. Claude calls: about {3 * questions + 1}")
    print("or more, as follow ups and answers that do not pass the check take more of them.")
    for role, model in made_with.models.items():
        print(f"  {role}: {model}", flush=True)
    start = time.perf_counter()
    log_event(
        logging.INFO,
        "tier1.interview.start",
        folder=interview.folder,
        profile=made_with.profile,
        seed=made_with.seed,
        questions=questions,
    )
    person: _Person | None = None
    finished = False
    try:
        async with open_candidate(client) as candidate:
            person = _Person(candidate, everything, sources)
            await _hold(interview, sources, client, person, questions)
        finished = True
    finally:
        log_event(
            logging.INFO if finished else logging.ERROR,
            "tier1.interview.end",
            claims=len(person.asked) if person else 0,
            misread=len(person.misread) if person else 0,
            unfair=len(person.unfair) if person else 0,
            seconds=round(time.perf_counter() - start, 3),
            finished=finished,
        )
        if not finished:
            print("The interview did not reach its end. The next run begins a new one.", flush=True)
    return SavedInterview(
        made_with=made_with,
        setup=setup,
        questions=questions,
        folder=interview.folder.name,
        misread=tuple(sorted(person.misread)),
        unfair=tuple(sorted(person.unfair)),
    )


class _Person:
    """Answers the interviewer as the assignments say."""

    def __init__(
        self, candidate: Candidate, assignments: Sequence[Assignment], sources: Mapping[str, str]
    ) -> None:
        self._candidate = candidate
        self._assignments = {a.claim.id: a for a in assignments}
        self._sources = sources
        self.asked: list[str] = []  # the claims, in order
        self.misread: set[str] = set()  # this and the next: see ``SavedInterview``
        self.unfair: set[str] = set()
        self._said: list[tuple[str, str]] = []  # the questions and answers about the last claim

    async def answer(self, claim_id: str, question: str) -> str:
        if claim_id not in self.asked:
            self.asked.append(claim_id)
            self._said = []
        assignment = self._assignments[claim_id]
        claim, kind, source = assignment.claim, assignment.kind, self._sources[claim_id]
        prompt = about(question, claim, source)
        if self._said:
            before = "\n\n".join(f"Interviewer: {q}\n\nPerson: {a}" for q, a in self._said)
            prompt += (
                "The interviewer asks on about the same statement. This was said about it before:\n"
                f"{marked(f'{before}\n')}\n\nThe next line is about all that this person says "
                "about the statement, before and now, taken together.\n"
            )
        prompt += how(kind)
        # The final grader grades all the answers about a claim together, so they are read so too.
        questions = "\n\n".join([*(q for q, _ in self._said), question])
        for _ in range(TRIES):
            answer = await self._candidate.write(prompt)
            answers = "\n\n".join([*(a for _, a in self._said), answer])
            reading = await self._candidate.read(about(questions, claim, source), answers)
            if reading.reads_as == kind:
                self.misread.discard(claim_id)
                break
            log_event(
                logging.WARNING,
                "tier1.check_failed",
                claim=claim_id,
                kind=kind,
                question=reading.question,
                reads_as=reading.reads_as,
            )
            self.misread.add(claim_id)
            prompt = another(kind, reading)
        self._said.append((question, answer))
        checked = "but it reads as something else" if claim_id in self.misread else "checked"
        if reading.question != "fair":
            self.unfair.add(claim_id)
            checked += f"; the question {reading.question}"
        print(f"{len(self.asked)}. Claim {claim_id}: answered as {kind}, {checked}", flush=True)
        return answer


async def _hold(
    interview: Interview,
    sources: dict[str, str],
    client: ModelClient,
    person: _Person,
    questions: int,
) -> None:
    """The interview of the app, with this person in place of its page."""
    waiting: asyncio.Queue[State | None] = asyncio.Queue()  # None: the interview is over
    problem = "it was stopped"

    async def send(message: ServerMessage) -> None:
        nonlocal problem
        if isinstance(message, Error):
            problem = message.message
        elif isinstance(message, State) and message.state in ("listening", "failed"):
            waiting.put_nowait(message)

    live = LiveInterview(interview, sources, client, lambda _: None, send)
    # A task of its own, because the sessions of the person belong to this one.
    running = asyncio.create_task(live.run())
    running.add_done_callback(lambda _: waiting.put_nowait(None))
    try:
        while state := await waiting.get():
            if state.state == "failed":
                raise HarnessError(problem)
            claim_id = interview.moves[-1].claim_id
            if claim_id not in person.asked and len(person.asked) == questions:
                live.stop("user")  # the claim is left open, so it counts as not asked
                continue
            assert state.question
            typing = asyncio.create_task(_keep_typing(live, state.question))
            try:
                question = interview.turns[state.question - 1].text
                answer = await person.answer(claim_id, question)
            finally:
                typing.cancel()
            live.hear(answer, state.question)
    finally:
        live.stop("closed")  # nothing, if it is over
        await running
    if interview.end is None or interview.end.incomplete:
        raise HarnessError(problem)


async def _keep_typing(live: LiveInterview, question: int) -> None:
    """So that the time Claude takes to answer does not count as a silence."""
    while True:
        live.typing(question)
        await asyncio.sleep(SILENCE_SECONDS / 4)


async def _measured(
    client: ModelClient,
    models: ModelConfig,
    settings: Settings,
    workspace: Path,
    folder: Path,
    saved: SavedInterview,
) -> SavedInterview:
    """Grade and score the interview, get the grades of the claims not asked, and compare."""
    start = time.perf_counter()
    print("\nThe final grades of the interview:")
    scores = await _final_scores(client, models, settings, folder)
    interview = load_interview(folder)
    grades = {claim.claim_id: claim.grade for claim in scores.claims}
    profile, seed = saved.made_with.profile, saved.made_with.seed
    claims = sum(len(topic.claims) for _, topic in interview.tree.walk())
    everything = assign(interview.tree, profile, seed, claims)

    reached = {a.topic_id for a in everything if a.claim.id in grades}
    pool = [a for a in everything if a.topic_id in reached]
    not_asked = [a for a in pool if a.claim.id not in grades]
    not_skipped = if_nothing_skipped(pool)
    print("\nThe other claims of the topics that were reached:")
    only = {(a.claim.id, a.kind) for a in not_asked + not_skipped}
    _, reference = await make_reference(client, models, workspace, profile, seed, only=only)

    given = _grades(reference)
    assumed = sorted({id_ for id_, kind in only if given[id_, kind][1]})
    would_get = grades | {a.claim.id: given[a.claim.id, a.kind][0] for a in not_asked}
    if_answered = would_get | {a.claim.id: given[a.claim.id, a.kind][0] for a in not_skipped}
    result = measure(
        interview.tree,
        SimulatedCandidate({a.claim.id: a.truth for a in everything}, if_answered, would_get),
        grades,
        ScoringSnapshot(**scores.snapshot.model_dump()),
        policy=interview.info.policy,
        profile=profile,
        run=seed,
        batch_runs=1,
        batch_seed=seed,
        split="held_out",  # nothing is fitted on it
        seed=seed,
        questions=saved.questions,
    )
    log_event(
        logging.INFO,
        "tier1.interview.measured",
        folder=folder,
        asked=result.asked,
        mastery=result.mastery,
        sampling_reference=result.sampling_reference,
        true_mastery=result.true_mastery,
        assumed=len(assumed),
        seconds=round(time.perf_counter() - start, 3),
    )
    return saved.model_copy(update={"assumed": tuple(assumed), "result": result})


async def _final_scores(
    client: ModelClient, models: ModelConfig, settings: Settings, folder: Path
) -> FinalScores:
    try:
        checked = await grade_and_score(client, models, settings, folder, lambda _: None)
        scores = checked.scores
        problem = "".join(f"\n  {failure.reason}" for failure in checked.failures)
    except NotRegraded as reason:
        scores, problem = None, f" {reason}"
    if scores is None or scores.provisional:
        raise HarnessError(
            f"The interview in {folder} has no final scores, so it cannot be measured:{problem}\n"
            "To make a new one, move the .json file of this candidate beside it away"
        )
    return scores


def _grades(reference: Reference) -> dict[tuple[str, str], tuple[Grade, bool]]:
    """The grade of each answer, and whether the right one stands in for a dropped one."""
    return {
        (entry.claim_id, entry.kind): (entry.grade or entry.right_grade, entry.grade is None)
        for entry in reference.entries + reference.if_answered
    }
