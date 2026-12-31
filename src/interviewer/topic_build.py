"""The topic tree (TOPIC-1, TOPIC-2): the planned topics with their claims, as ``topics.json``.

Claude writes the claims of each main topic, with all that is below it, in a session of its own.
"""

import json
import logging
import tempfile
import time
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from interviewer.config import Settings
from interviewer.ingest import ContentError, content_hash, copy_content, locked_content
from interviewer.jobs import work_through
from interviewer.logs import log_event
from interviewer.model import ModelClient
from interviewer.model_config import ModelConfig
from interviewer.summaries import Chunk, save, side_by_side
from interviewer.topic_plan import (
    DATA_NOTE,
    Modeler,
    OutlineTopic,
    Plan,
    Question,
    make_plan,
    make_tree,
)
from interviewer.tree import (
    CLAIMS,
    Claim,
    LineSource,
    TopicTree,
    TreeError,
    check_fits,
    level_shares,
    load_tree,
    normalized,
    shape_problems,
)
from interviewer.usable import Unusable

# Also for a topic that is written again (``regenerate``). After a change to them, or to the prompt
# below, the answers that are saved are not used any more.
TEXT_RULE = """\
- text: one short statement, true by the content, that an answer in the person's own words can be \
checked against. It stands on its own, without "this file" or "the function above". Ask for \
understanding, such as what, why and what happens when, not for line numbers or exact wording."""
SOURCE_RULES = """\
- file, first_line, last_line: the lines that show that the claim is true, as few as will do. \
Take them from the points, or read the file to find them. Give the file as the points name it, \
without the folder "files".
- difficulty: easy for core knowledge, medium, or hard for details that only close study gives."""

SYSTEM_PROMPT = f"""\
You prepare an interview that tests how well a person understands some content, such as a code \
repository or a set of documents. Its topics are planned. You get one main topic with all that is \
below it, and write the claims of each of these topics: what a person who masters it knows. Each \
claim is the basis of one question.

- {CLAIMS[0]} to {CLAIMS[1]} claims for every topic, more for a topic with more in it. A topic \
with subtopics gets claims about its own core idea; what belongs to a subtopic goes there.
{TEXT_RULE}
- No claim says the same as another one, also not of another topic in the plan. None is \
about lines that the plan leaves out of the interview.
{SOURCE_RULES}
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

    One that is there is never replaced, because it may have been changed by hand. If it was made
    from other content, that is an error.
    """
    file = workspace / "topics.json"
    if file.exists():
        tree = load_tree(file)
        with locked_content(workspace) as now:
            check_fits(tree, now, file)
        return BuildResult(tree, file, None)
    # One copy for everything, so that all of it is of the same version (see ``summarize``).
    with tempfile.TemporaryDirectory(prefix="interviewer-", ignore_cleanup_errors=True) as folder:
        copy = Path(folder)
        content = copy_content(workspace, copy)
        modeler = Modeler(client, models, settings, workspace, copy, content)
        tree, plan = await _build(
            modeler, content, side_by_side(models, modeler.model), workspace, file
        )
    return BuildResult(tree, file, plan)


async def _build(
    modeler: Modeler, content: list[tuple[str, str]], sessions: int, workspace: Path, file: Path
) -> tuple[TopicTree, Plan]:
    start = time.perf_counter()
    log_event(logging.INFO, "topic.build.start", parts=len(modeler.chunks), model=modeler.model)
    pools: dict[str, tuple[Claim, ...]] = {}
    unusable = 0
    finished = False
    try:
        plan = await make_plan(modeler)
        lines = _included_lines(modeler.chunks, plan, content)
        pools, unusable = await _write_claims(modeler, plan, lines, sessions)
        tree = make_tree(plan.topics, pools)
        problems = shape_problems(tree)
        if problems:  # every answer was checked, so this is a mistake in the app
            raise TreeError(f"the topic tree that was built has shape problems: {problems}")
        made_from = content_hash((name, text.encode()) for name, text in content)
        # The proposed shares (TOPIC-7): the default ones, written out so that they can be changed.
        tree = tree.model_copy(
            update={
                "level_shares": level_shares(tree),
                "content_hash": made_from,
                "left_out": _left_out(plan, lines),
            }
        )
        _publish(tree, workspace, file)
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


def _publish(tree: TopicTree, workspace: Path, file: Path) -> None:
    """Save the tree, unless the content or the file itself was replaced during the build."""
    with locked_content(workspace) as now:
        if tree.content_hash != now:
            raise ContentError(
                "`interviewer ingest` replaced the content during the build, so the topic tree is "
                "not saved. Run this again to build it from the new content"
            )
        if file.exists():
            raise TreeError(f"{file} was made by something else during the build. It is kept")
        try:
            save(tree.model_dump_json(indent=2, exclude_none=True), file)
        except OSError as error:
            raise ContentError(f"cannot write {file}: {error.strerror}") from error


# The claims of topics by the id of the topic, and how many claims were left out.
Pools = tuple[dict[str, tuple[Claim, ...]], int]
# The lines of each file that a claim can be about, by their numbers.
Lines = dict[str, dict[int, str]]


async def _write_claims(modeler: Modeler, plan: Plan, lines: Lines, sessions: int) -> Pools:
    topics = plan.topics
    listed = "".join(f"{id_} {topic.title}: {topic.about}\n" for id_, topic in topics.items())
    left_out = "".join(
        f"- {json.dumps(span.file, ensure_ascii=False)}, lines {span.first_line} to "
        f"{span.last_line}\n"
        for chunk, _ in plan.left_out
        for span in chunk.spans
    )
    if left_out:
        listed += f"\nLeft out of the interview, so no claim is about these lines:\n{left_out}"
    branches: dict[str, dict[str, OutlineTopic]] = {}
    for id_, topic in topics.items():
        branches.setdefault(id_.split(".")[0], {})[id_] = topic

    def question(main: str, taken: dict[str, str]) -> Question[BranchClaims, Pools]:
        """``taken``: the claims that other main topics have, by their normalized text."""
        branch = branches[main]
        parts = sorted({part for topic in branch.values() for part in topic.parts})
        material = f"The plan:\n{listed}\n{modeler.material(parts)}"
        if taken:
            others = "".join(f"- {text}\n" for text in taken.values())
            material += f"\nClaims that other topics have, so do not write them again:\n{others}"
        return Question(
            what=f"claims for topic {main}",
            event="topic.build",
            form=BranchClaims,
            system_prompt=SYSTEM_PROMPT,
            material=material,
            task=f"\n\nWrite the claims of these topics: {', '.join(branch)}",
            read=partial(read_claims, branch, lines, set(taken)),
        )

    questions = {main: question(main, {}) for main in branches}
    done = {main: modeler.saved(asked) for main, asked in questions.items()}
    missing = [main for main, found in done.items() if found is None]
    print(f"Main topics: {len(done)}, claims already written: {len(done) - len(missing)}")
    lookups = ", and more for lookups" if missing else ""
    print(f"Claude calls that follow: {len(missing)}, to {modeler.model}{lookups}", flush=True)

    async def job(main: str) -> None:
        found = await modeler.ask(questions[main])
        done[main] = found
        count = sum(len(pool) for pool in found[0].values())
        print(f"Topic {main} {topics[main].title}: claims: {count}", flush=True)

    pools: dict[str, tuple[Claim, ...]] = {}
    unusable = 0
    finished = False
    try:
        await work_through([partial(job, main) for main in missing], sessions)
        # The sessions did not see each other's claims. So now each answer is read again without
        # the claims of the topics before it, and asked for again if too few remain.
        taken: dict[str, str] = {}
        for main in branches:
            asked = replace(
                questions[main], read=partial(read_claims, branches[main], lines, set(taken))
            )
            found = modeler.saved(asked)
            if found is None:
                again = question(main, taken)
                found = modeler.saved(again)
                if found is None:
                    print(f"Topic {main} repeats claims of other topics: asking again", flush=True)
                    found = await modeler.ask(again)
            pools |= found[0]
            unusable += found[1]
            for pool in found[0].values():
                taken |= {normalized(claim.text): claim.text for claim in pool}
        finished = True
    finally:
        if not finished:
            print("Not finished. What is done is saved: run it again for the rest.", flush=True)
    return pools, unusable


def _included_lines(chunks: list[Chunk], plan: Plan, content: list[tuple[str, str]]) -> Lines:
    """All lines but those of the parts that the plan left out."""
    left_out = [chunk for chunk, _ in plan.left_out]
    texts = {name: text.removesuffix("\n").split("\n") for name, text in content}
    lines: Lines = {name: {} for name in texts}
    for chunk in chunks:
        if chunk not in left_out:
            for span in chunk.spans:
                for number in range(span.first_line, span.last_line + 1):
                    lines[span.file][number] = texts[span.file][number - 1]
    return lines


def _left_out(plan: Plan, lines: Lines) -> tuple[LineSource, ...]:
    """The lines that no claim can be about. A long line can be in two parts, one of them used."""
    spans = []
    for chunk, _ in plan.left_out:
        for span in chunk.spans:
            unused = [
                number
                for number in range(span.first_line, span.last_line + 1)
                if number not in lines[span.file]
            ]
            if unused:
                spans.append(LineSource(file=span.file, first_line=unused[0], last_line=unused[-1]))
    return tuple(spans)


def read_claims(
    branch: dict[str, OutlineTopic], lines: Lines, taken: set[str], answer: BranchClaims
) -> Pools:
    """Claims that cannot be used are left out, if enough remain."""
    if sorted(topic.topic for topic in answer.topics) != sorted(branch):
        raise Unusable(f"\n  it must have each of these topics once: {', '.join(branch)}")
    given = {topic.topic: topic.claims for topic in answer.topics}
    fewest, most = CLAIMS
    seen = {"", *taken}
    pools: dict[str, tuple[Claim, ...]] = {}
    problems = []
    unusable = 0
    for id_, topic in branch.items():
        right = []
        for claim in given[id_]:
            text = normalized(claim.text)
            if text not in seen and _leads_to_text(claim, lines):
                right.append(claim)
                seen.add(text)
        wrong = len(given[id_]) - len(right)
        unusable += wrong
        if not fewest <= len(right) <= most:
            problems.append(
                f"\n  {id_} {topic.title!r}: {len(right)} usable claims, must be {fewest} to "
                f"{most} (not usable, because the text is empty or the same as another one, or "
                f"the lines are empty, left out of the interview or do not exist: {wrong})"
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


def _leads_to_text(claim: ClaimAnswer, lines: Lines) -> bool:
    of_file = lines.get(claim.file, {})
    span = range(claim.first_line, claim.last_line + 1)
    return all(number in of_file for number in span) and any(of_file[n].strip() for n in span)
