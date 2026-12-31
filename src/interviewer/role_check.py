"""The model role check (MODEL-4): is the cheapest model of a role good enough?

Each role does the same work with its own model and with the next stronger one that is allowed. The
grader and the interviewer grade answers whose right grade is known (see ``role_answers``), and the
topic modeler builds a topic tree of the content.
"""

import logging
import shutil
import tempfile
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any, get_args

from interviewer import ask, grader, topic_plan
from interviewer.ask import Asked, Exchange, Interviewer, claim_sources
from interviewer.config import Settings
from interviewer.grader import grade_answers, open_grader
from interviewer.harness import HarnessError
from interviewer.ingest import ContentError, locked_files
from interviewer.jobs import work_through
from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelSession, Reply, UnusableAnswer
from interviewer.model_config import ModelConfig
from interviewer.policy import Move
from interviewer.reference import BATCH, SIDE_BY_SIDE, as_turns, tree_version
from interviewer.role_answers import KnownAnswer, make_answers
from interviewer.score import Grade
from interviewer.summaries import summarize
from interviewer.tier1 import RIGHT_GRADE
from interviewer.topic_build import build_topics
from interviewer.tree import TopicTree
from interviewer.tree_edit import read_usable_tree

# The share that must be right or usable. A model below it is never chosen.
# Tier 0 assumes a grader that is right 9 times in 10. A topic modeler's unusable answer only costs
# another call, and until about 1 in 4 that is cheaper than a stronger model for every call.
ENOUGH = {ask.ROLE: 0.9, grader.ROLE: 0.9, topic_plan.ROLE: 0.75}
CHECKED_ROLES = tuple(ENOUGH)

# Grades settle a default only with this many answers, and this share of those that were asked for:
# what is left out is not random, such as all answers of one kind, which are a quarter or more.
MIN_ANSWERS = 20
MIN_SHARE = 0.8


@dataclass
class Result:
    """What one model did in a role."""

    model: str
    good: int = 0  # right grades, or answers that passed the shape checks
    total: int = 0
    finished: bool = True  # False: a topic modeler that gave no usable answer to a question
    prompts: int = 0
    questions: int = 0  # prompts without those that ask again after an unusable answer
    calls: int = 0  # prompts, and each time Claude went on after a lookup
    usage: Counter[str] = field(default_factory=Counter)  # also of calls without a usable answer

    @property
    def quality(self) -> tuple[bool, float]:
        """To compare two of them."""
        return self.finished, self.good / self.total if self.total else 0

    def enough(self, role: str) -> bool:
        return self.quality >= (True, ENOUGH[role])


def candidate(role: str, model: str) -> str:
    return f"{role} ({model})"


def with_candidates(models: ModelConfig) -> ModelConfig:
    """With a role for each model to check, so that one client, with its caps, can use them all.

    And one for the model that asks the questions of the answers to grade.
    """
    added = {
        candidate(role, model): (model, models.sources[role])
        for role in CHECKED_ROLES
        for model in _models_of(models, role)
    }
    strongest = models.strongest()
    added[candidate(ask.ROLE, strongest)] = (strongest, "allowed_models")
    return replace(
        models,
        models=models.models | {name: model for name, (model, _) in added.items()},
        sources=models.sources | {name: source for name, (_, source) in added.items()},
    )


def _models_of(models: ModelConfig, role: str) -> list[str]:
    stronger = models.next_stronger(role)
    return [models.model_for(role), *([stronger] if stronger else [])]


def choose(role: str, results: Sequence[Result]) -> Result | None:
    """The cheapest model that is good enough. None: none is, so the check settles nothing.

    ``results``: from the cheapest model, which is the role's own, to the strongest.
    """
    return next((result for result in results if result.enough(role)), None)


async def check_roles(
    client: ModelClient,
    models: ModelConfig,
    settings: Settings,
    workspace: Path,
    roles: Sequence[str],
    claims: int,
    seed: int,
) -> None:
    """Print a table for each role as soon as it is done.

    ``client``: made with ``with_candidates``.
    """
    folder = workspace.resolve()
    tree = read_usable_tree(folder.parent, folder.name).tree
    sources = claim_sources(folder, tree)
    entries: list[KnownAnswer] = []
    # What the numbers in the log are about.
    setup: dict[str, object] = {
        "workspace": folder.name,
        "tree": tree_version(tree),
        "configured": models.models,
    }
    about_answers: dict[str, object] = {}
    too_few = ""  # why the grades settle nothing
    if set(roles) - {topic_plan.ROLE}:
        # Not from the interviewer's own model: if that fails, the check must still go on.
        questions_from = models.strongest()
        writer = _Measured(client, ask.ROLE, Result(questions_from))
        everything = await make_answers(
            writer, models, questions_from, folder, tree, sources, claims, seed
        )
        entries = [entry for entry in everything if not entry.problem]
        without = Counter(entry.problem for entry in everything if entry.problem)
        print(f"Answers to grade: {len(entries)} of {len(everything)}")
        for problem, count in without.items():
            print(f"  Left out for every model, {problem}: {count}")
        if not entries:
            raise HarnessError("No answer passed the check, so there is nothing to grade")
        if len(entries) < max(MIN_ANSWERS, MIN_SHARE * len(everything)):
            too_few = (
                f"{len(entries)} usable answers of {len(everything)} are too few. A default "
                f"needs at least {MIN_ANSWERS}, and {MIN_SHARE:.0%} of those asked for"
            )
        about_answers = {
            "seed": seed,
            "claims": claims,
            "answers": len(entries),
            "left_out": sum(without.values()),
            "questions_from": questions_from,
            "enough_answers": not too_few,
        }
    for role in roles:
        of_role = setup | ({} if role == topic_plan.ROLE else about_answers)
        results = []
        for model in _models_of(models, role):
            print(f"\n{role} with {model} ...", flush=True)
            result = Result(model)
            measured = _Measured(client, role, result)
            start = time.perf_counter()
            finished = False
            log_event(logging.INFO, "tier1.models.start", role=role, model=model, **of_role)
            try:
                if role == topic_plan.ROLE:
                    own = replace(models, models=models.models | {role: model})
                    await _build(measured, own, settings, folder, result)
                else:
                    grade = _grade_finally if role == grader.ROLE else _grade_provisionally
                    batches = [entries[at : at + BATCH] for at in range(0, len(entries), BATCH)]
                    jobs = [partial(grade, measured, tree, sources, b, result) for b in batches]
                    await work_through(jobs, SIDE_BY_SIDE)
                finished = True
            finally:
                log_event(
                    logging.INFO if finished else logging.ERROR,
                    "tier1.models.end",
                    role=role,
                    model=model,
                    good=result.good,
                    total=result.total,
                    usable=result.finished,
                    retries=result.prompts - result.questions,
                    calls=result.calls,
                    usage=dict(result.usage),
                    seconds=round(time.perf_counter() - start, 3),
                    finished=finished,
                    **of_role,
                )
            results.append(result)
        _show(role, results, "" if role == topic_plan.ROLE else too_few)


async def _grade_finally(
    client: ModelClient,
    tree: TopicTree,
    sources: dict[str, str],
    entries: Sequence[KnownAnswer],
    result: Result,
) -> None:
    claims = {claim.id: claim.text for _, topic in tree.walk() for claim in topic.claims}
    async with open_grader(client) as session:
        for entry in entries:
            result.total += 1
            result.questions += 1
            turns = as_turns(entry.question, entry.answer)
            source = sources[entry.claim_id]
            try:
                grade, _ = await grade_answers(
                    session, entry.claim_id, claims[entry.claim_id], source, turns, lambda _: None
                )
            except UnusableAnswer:
                continue
            result.good += grade == RIGHT_GRADE[entry.kind]


async def _grade_provisionally(
    client: ModelClient,
    tree: TopicTree,
    sources: dict[str, str],
    entries: Sequence[KnownAnswer],
    result: Result,
) -> None:
    """As in an interview, with the next question, but the answer must be graded at once."""
    claims = [(topic.id, claim.id) for _, topic in tree.walk() for claim in topic.claims]
    after = dict(zip([id_ for _, id_ in claims], claims[1:] + claims[:1], strict=True))
    async with client.open_session(ask.ROLE, ask.SYSTEM_PROMPT) as session:
        interviewer = Interviewer(session, tree, sources)
        for entry in entries:
            result.total += 1
            result.questions += 1
            move = Move(*after[entry.claim_id], "model role check")
            moves = dict.fromkeys(get_args(Grade), move)
            exchange = Exchange(entry.claim_id, entry.question, entry.answer)
            try:
                async for item in interviewer.next_question([exchange], moves, steps=False):
                    if isinstance(item, Asked):
                        result.good += item.grade == RIGHT_GRADE[entry.kind]
            except UnusableAnswer:
                continue


async def _build(
    client: ModelClient, models: ModelConfig, settings: Settings, workspace: Path, result: Result
) -> None:
    """A whole topic tree, in a copy of the workspace, so that the real one stays as it is."""
    await summarize(client, models, workspace)  # the same for each model, and kept
    with tempfile.TemporaryDirectory(prefix="interviewer-", ignore_cleanup_errors=True) as folder:
        copy = Path(folder).resolve() / workspace.name
        try:
            with locked_files(workspace):  # no ingest can replace them meanwhile
                for part in ("source", "summaries"):
                    shutil.copytree(workspace / part, copy / part)
        except OSError as error:
            raise ContentError(f"cannot copy the workspace: {error}") from error
        try:
            await build_topics(client, models, settings, copy)
        except UnusableAnswer as error:
            result.finished = False
            print(f"No topic tree: {error}", flush=True)


class _Measured:
    """A ``ModelClient`` that does one role with the model to check, and counts what that takes."""

    def __init__(self, client: ModelClient, role: str, result: Result) -> None:
        self._client = client
        self._role = role
        self._result = result

    @asynccontextmanager
    async def open_session(
        self,
        role: str,
        system_prompt: str,
        schema: dict[str, Any] | None = None,
        read_folder: Path | None = None,
        before_call: Callable[[bool], Awaitable[object]] | None = None,
    ) -> AsyncIterator[ModelSession]:
        if role != self._role:  # such as a summary for the topic modeler
            async with self._client.open_session(
                role, system_prompt, schema, read_folder, before_call
            ) as session:
                yield session
            return
        result = self._result

        async def further_call(started: bool) -> None:
            result.calls += 1
            if before_call:
                await before_call(started)

        name = candidate(role, result.model)
        async with self._client.open_session(
            name, system_prompt, schema, read_folder, further_call
        ) as session:
            measured = _MeasuredSession(session, result)
            if role != topic_plan.ROLE:
                yield measured
                return
            # Each session is one question, and it ends well once an answer passes the checks.
            result.questions += 1
            try:
                yield measured
                result.good += 1
            finally:
                result.total += measured.prompts


class _MeasuredSession:
    def __init__(self, session: ModelSession, result: Result) -> None:
        self._session = session
        self._result = result
        self.prompts = 0

    async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        self.prompts += 1
        self._result.prompts += 1
        self._result.calls += 1
        try:
            async for item in self._session.send(prompt):
                if isinstance(item, Reply):
                    self._result.usage.update(item.usage)
                yield item
        except UnusableAnswer as error:
            self._result.usage.update(error.usage)
            raise

    async def interrupt(self) -> None:
        await self._session.interrupt()


def _show(role: str, results: Sequence[Result], too_few: str) -> None:
    """``too_few``: why these results settle nothing, whatever they are."""
    measure = "Usable answers" if role == topic_plan.ROLE else "Right grades"
    print(f"\nRole {role}, at least {ENOUGH[role]:.0%} needed:")
    print(
        f"{'Model':<20}{measure:>20}{'Asked again':>13}{'Calls':>7}"
        f"{'Input tokens':>14}{'From cache':>12}{'Output':>9}"
    )
    for result in results:
        share = f"{result.good} of {result.total} ({100 * result.quality[1]:.1f}%)"
        usage = result.usage
        new = usage["input_tokens"] + usage["cache_creation_input_tokens"]
        print(
            f"{result.model:<20}{share:>20}{result.prompts - result.questions:13}{result.calls:7}"
            f"{new:14,}{usage['cache_read_input_tokens']:12,}{usage['output_tokens']:9,}"
        )
        if not result.finished:
            print("  It did not get a topic tree done.")
    own, chosen = results[0], choose(role, results)
    if too_few:
        print(f"Not settled: {too_few}.", flush=True)
    elif chosen is own:
        print(f"Chosen: {own.model}, because the cheaper one is good enough", flush=True)
    elif chosen:
        print(f"Chosen: {chosen.model}, because {own.model} falls short", flush=True)
    else:
        print("Not settled: no model that was tried is good enough, so none is chosen.")
        if len(results) == 1:
            print("No stronger model is allowed.")
        best = max(results, key=lambda result: result.quality)
        if best.finished and best.good:
            print(f"The best for further tests, but not as a default: {best.model}", flush=True)
