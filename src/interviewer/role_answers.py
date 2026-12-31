"""The answers that the model role check has graded: the same ones for every model.

They are made and checked as in ``tier1``. Neither the grader nor the interviewer's own model has a
part in it, so one that does not work cannot keep the check from comparing it with another.
"""

from collections.abc import Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from interviewer import ask, tier1
from interviewer.harness import HarnessError
from interviewer.jobs import work_through
from interviewer.locks import LockError, one_at_a_time
from interviewer.model import ModelClient, UnusableAnswer
from interviewer.model_config import ModelConfig
from interviewer.reference import BATCH, FOLDER, SIDE_BY_SIDE, tree_version
from interviewer.summaries import save
from interviewer.tier1 import Assignment, Kind, assign, open_answerer
from interviewer.tree import TopicTree

PROFILE = "uniform_partial"  # its answers are of every kind


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class KnownAnswer(_Model):
    claim_id: str
    kind: Kind  # how it was answered, so the right grade is known
    question: str
    answer: str
    # Why it cannot be used. It is not tried again, so that later runs have the same answers.
    problem: Literal["no answer passed the check", "Claude gave none"] | None


class _Answers(_Model):
    tree: str  # its version
    seed: int
    questions_from: str  # the model
    answers_from: str
    prompts: tuple[str, str]  # the versions of what the two are told
    entries: tuple[KnownAnswer, ...]


async def make_answers(
    client: ModelClient,
    models: ModelConfig,
    questions_from: str,
    workspace: Path,
    tree: TopicTree,
    sources: Mapping[str, str],
    claims: int,
    seed: int,
) -> list[KnownAnswer]:
    """One for each of this many random claims. Each is saved at once, and made only once.

    ``client``: asks the questions with the model ``questions_from``.
    """
    file = workspace / FOLDER / f"models-{seed}.json"
    nothing = _Answers(
        tree=tree_version(tree),
        seed=seed,
        questions_from=questions_from,
        answers_from=models.model_for(tier1.ROLE),
        prompts=(ask.PROMPTS_VERSION, tier1.PROMPTS_VERSION),
        entries=(),
    )
    picked = assign(tree, PROFILE, seed, claims)
    try:
        file.parent.mkdir(exist_ok=True)
        with one_at_a_time(file.with_suffix(".lock")):
            done = {entry.claim_id: entry for entry in _load(file, nothing)}
            missing = [a for a in picked if a.claim.id not in done]
            print(f"Answers: {len(picked)}, to make: {len(missing)}")
            if missing:
                fewest, most = 3 * len(missing), 3 * tier1.TRIES * len(missing)
                print(f"Claude calls that follow: {fewest} to {most}, more if one is unusable")
                print(f"  questions: {questions_from}")
                print(f"  answers and their check: {nothing.answers_from}", flush=True)

            async def job(batch: Sequence[Assignment]) -> None:
                async with open_answerer(client, tree, sources) as answerer:
                    for assignment in batch:
                        entry = await _answer(answerer, assignment)
                        done[entry.claim_id] = entry
                        entries = tuple(done.values())
                        saved = nothing.model_copy(update={"entries": entries})
                        save(saved.model_dump_json(indent=2), file)
                        print(f"Claim {entry.claim_id}: {entry.problem or 'answered'}", flush=True)

            batches = [missing[at : at + BATCH] for at in range(0, len(missing), BATCH)]
            await work_through([partial(job, batch) for batch in batches], SIDE_BY_SIDE)
            return [done[a.claim.id] for a in picked]
    except LockError as error:
        raise HarnessError(f"Another run makes these answers. Try later ({error})") from error
    except OSError as error:
        raise HarnessError(f"cannot use {file}: {error.strerror}") from error


async def _answer(answerer: tier1.Answerer, assignment: Assignment) -> KnownAnswer:
    id_, kind = assignment.claim.id, assignment.kind
    try:
        given = await answerer.answer(assignment)
    except UnusableAnswer:
        return KnownAnswer(
            claim_id=id_, kind=kind, question="", answer="", problem="Claude gave none"
        )
    problem: Literal["no answer passed the check"] | None = None
    if not given.matches:
        problem = "no answer passed the check"
    return KnownAnswer(
        claim_id=id_, kind=kind, question=given.question, answer=given.answer, problem=problem
    )


def _load(file: Path, nothing: _Answers) -> tuple[KnownAnswer, ...]:
    """What earlier runs saved. It cost many calls, so what cannot be used is not replaced."""
    try:
        saved = _Answers.model_validate_json(file.read_bytes())
    except FileNotFoundError:
        return ()
    except ValidationError as error:
        raise HarnessError(f"{file} is damaged. Move it away to make a new one") from error
    if saved.model_copy(update={"entries": ()}) != nothing:
        raise HarnessError(
            f"{file} was made with another topic tree, model or version of the prompts. "
            "Move it away to make a new one"
        )
    return saved.entries
