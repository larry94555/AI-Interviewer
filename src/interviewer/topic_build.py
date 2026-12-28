"""The topic tree (TOPIC-1, TOPIC-2): the planned topics with their claims, as ``topics.json``.

Claude writes the claims of each main topic, with all that is below it, in a session of its own.
"""

import logging
import tempfile
import time
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from interviewer.config import Settings
from interviewer.ingest import ContentError, copy_content
from interviewer.jobs import work_through
from interviewer.logs import log_event
from interviewer.model import ModelClient
from interviewer.model_config import ModelConfig
from interviewer.summaries import save, side_by_side
from interviewer.topic_plan import (
    DATA_NOTE,
    Modeler,
    OutlineTopic,
    Plan,
    Question,
    Unusable,
    make_plan,
    make_tree,
)
from interviewer.tree import (
    CLAIMS,
    Claim,
    LineSource,
    TopicTree,
    TreeError,
    load_tree,
    shape_problems,
)

SYSTEM_PROMPT = f"""\
You prepare an interview that tests how well a person understands some content, such as a code \
repository or a set of documents. Its topics are planned. You get one main topic with all that is \
below it, and write the claims of each of these topics: what a person who masters it knows. Each \
claim is the basis of one question.

- {CLAIMS[0]} to {CLAIMS[1]} claims for every topic, more for a topic with more in it. A topic \
with subtopics gets claims about its own core idea; what belongs to a subtopic goes there.
- text: one short statement, true by the content, that an answer in the person's own words can be \
checked against. It stands on its own, without "this file" or "the function above". Ask for \
understanding, such as what, why and what happens when, not for line numbers or exact wording.
- No claim says the same as another one, also not of another topic in the plan.
- file, first_line, last_line: the lines that show that the claim is true, as few as will do. \
Take them from the points, or read the file to find them. Give the file as the points name it, \
without the folder "files".
- difficulty: easy for core knowledge, medium, or hard for details that only close study gives.
- topic: the id of the topic, as in the plan.

{DATA_NOTE}"""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ClaimAnswer(_Model):
    text: str
    file: str
    first_line: int
    last_line: int
    difficulty: Literal["easy", "medium", "hard"]


class TopicClaims(_Model):
    topic: str
    claims: list[ClaimAnswer]


class BranchClaims(_Model):
    """What Claude answers for one main topic."""

    topics: list[TopicClaims]


@dataclass(frozen=True)
class BuildResult:
    tree: TopicTree
    file: Path
    plan: Plan | None  # None: the tree was there already


async def build_topics(
    client: ModelClient, models: ModelConfig, settings: Settings, workspace: Path
) -> BuildResult:
    """The topic tree of the content: the one that is there, or a new one.

    One that is there is never replaced, because it may have been changed by hand.
    """
    file = workspace / "topics.json"
    if file.exists():
        return BuildResult(load_tree(file), file, None)
    # One copy for everything, so that all of it is of the same version (see ``summarize``).
    with tempfile.TemporaryDirectory(prefix="interviewer-", ignore_cleanup_errors=True) as folder:
        copy = Path(folder)
        content = copy_content(workspace, copy)
        modeler = Modeler(client, models, settings, workspace, copy, content)
        lines = {name: text.removesuffix("\n").split("\n") for name, text in content}
        tree, plan = await _build(modeler, lines, side_by_side(models, modeler.model))
    if file.exists():  # since then
        return BuildResult(load_tree(file), file, None)
    try:
        save(tree.model_dump_json(indent=2, exclude_none=True), file)
    except OSError as error:
        raise ContentError(f"cannot write {file}: {error.strerror}") from error
    return BuildResult(tree, file, plan)


async def _build(
    modeler: Modeler, lines: dict[str, list[str]], sessions: int
) -> tuple[TopicTree, Plan]:
    start = time.perf_counter()
    log_event(logging.INFO, "topic.build.start", parts=len(modeler.chunks), model=modeler.model)
    pools: dict[str, tuple[Claim, ...]] = {}
    unusable = 0
    finished = False
    try:
        plan = await make_plan(modeler)
        pools, unusable = await _write_claims(modeler, plan.topics, lines, sessions)
        tree = make_tree(plan.topics, pools)
        problems = shape_problems(tree)
        if problems:  # every answer was checked, so this is a mistake in the app
            raise TreeError(f"the topic tree that was built has shape problems: {problems}")
        finished = True
        return tree, plan
    finally:
        log_event(
            logging.INFO if finished else logging.ERROR,
            "topic.build.end",
            topics=len(pools),
            claims=sum(len(pool) for pool in pools.values()),
            unusable_claims=unusable,
            retries=modeler.retries,
            seconds=round(time.perf_counter() - start, 3),
            finished=finished,
        )


# The claims of topics by the id of the topic, and how many claims were left out.
_Pools = tuple[dict[str, tuple[Claim, ...]], int]


async def _write_claims(
    modeler: Modeler, topics: dict[str, OutlineTopic], lines: dict[str, list[str]], sessions: int
) -> _Pools:
    plan = "".join(f"{id_} {topic.title}: {topic.about}\n" for id_, topic in topics.items())
    questions = {}
    for main in (id_ for id_ in topics if "." not in id_):
        branch = {id_: topic for id_, topic in topics.items() if id_.split(".")[0] == main}
        parts = sorted({part for topic in branch.values() for part in topic.parts})
        questions[main] = Question(
            what=f"claims for topic {main}",
            event="topic.build",
            form=BranchClaims,
            system_prompt=SYSTEM_PROMPT,
            material=f"The plan:\n{plan}\n{modeler.material(parts)}",
            task=f"\n\nWrite the claims of these topics: {', '.join(branch)}",
            read=partial(_read_claims, branch, lines),
        )
    done = {main: modeler.saved(question) for main, question in questions.items()}
    missing = [main for main, found in done.items() if found is None]
    print(f"Main topics: {len(done)}, claims already written: {len(done) - len(missing)}")
    lookups = ", and more for lookups" if missing else ""
    print(f"Claude calls that follow: {len(missing)}, to {modeler.model}{lookups}", flush=True)

    async def job(main: str) -> None:
        found = await modeler.ask(questions[main])
        done[main] = found
        count = sum(len(pool) for pool in found[0].values())
        print(f"Topic {main} {topics[main].title}: claims: {count}", flush=True)

    try:
        await work_through([partial(job, main) for main in missing], sessions)
    finally:
        if None in done.values():
            print("Not finished. What is done is saved: run it again for the rest.", flush=True)
    found = [branch for branch in done.values() if branch]
    pools = {id_: pool for claims, _ in found for id_, pool in claims.items()}
    return pools, sum(unusable for _, unusable in found)


def _read_claims(
    branch: dict[str, OutlineTopic], lines: dict[str, list[str]], answer: BranchClaims
) -> _Pools:
    """Claims that cannot be used are left out, if enough remain."""
    if sorted(topic.topic for topic in answer.topics) != sorted(branch):
        raise Unusable(f"\n  it must have each of these topics once: {', '.join(branch)}")
    given = {topic.topic: topic.claims for topic in answer.topics}
    fewest, most = CLAIMS
    seen = {""}
    pools: dict[str, tuple[Claim, ...]] = {}
    problems = []
    unusable = 0
    for id_, topic in branch.items():
        right = []
        for claim in given[id_]:
            text = " ".join(claim.text.casefold().split())
            if text not in seen and _leads_to_text(claim, lines):
                right.append(claim)
                seen.add(text)
        wrong = len(given[id_]) - len(right)
        unusable += wrong
        if not fewest <= len(right) <= most:
            problems.append(
                f"\n  {id_} {topic.title!r}: {len(right)} usable claims, must be {fewest} to "
                f"{most} (not usable, because the text is empty or the same as another one, or "
                f"the lines are empty or do not exist: {wrong})"
            )
        pools[id_] = tuple(
            Claim(
                id=f"{id_}-c{number}",
                text=claim.text,
                source=LineSource(
                    file=claim.file, first_line=claim.first_line, last_line=claim.last_line
                ),
                difficulty=claim.difficulty,
            )
            for number, claim in enumerate(right, start=1)
        )
    if problems:
        raise Unusable("".join(problems))
    return pools, unusable


def _leads_to_text(claim: ClaimAnswer, lines: dict[str, list[str]]) -> bool:
    of_file = lines.get(claim.file, [])
    return 1 <= claim.first_line <= claim.last_line <= len(of_file) and any(
        line.strip() for line in of_file[claim.first_line - 1 : claim.last_line]
    )
