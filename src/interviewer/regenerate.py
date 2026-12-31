"""Having Claude write one topic of a tree again, with all that is below it (TOPIC-8).

It takes minutes, so it runs in the background, and the page asks how far it is.
"""

import asyncio
import json
import logging
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from functools import partial
from itertools import count
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from interviewer.config import ConfigError, Settings
from interviewer.ingest import ContentError, content_hash, copy_content
from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelError
from interviewer.model_config import ModelConfig
from interviewer.summaries import Chunk
from interviewer.topic_build import (
    SOURCE_RULES,
    TEXT_RULE,
    BranchClaims,
    ClaimAnswer,
    Lines,
    TopicClaims,
    read_claims,
)
from interviewer.topic_plan import (
    DATA_NOTE,
    Modeler,
    OutlineTopic,
    Question,
    make_topic,
)
from interviewer.tree import (
    CLAIMS,
    SUBTOPICS,
    LineSource,
    Topic,
    TopicTree,
    TreeError,
    check_fits,
    normalized,
    shape_problems,
)
from interviewer.tree_edit import (
    TREE_FILE,
    EditRefused,
    NoTree,
    find_topic,
    read_tree,
    save_topic,
    with_topic,
)
from interviewer.usable import Unusable
from interviewer.usage import CapReached

SYSTEM_PROMPT = f"""\
You prepare an interview that tests how well a person understands some content, such as a code \
repository or a set of documents. There is a tree of topics, from the core ideas down to details, \
and each topic has claims: what a person who masters it knows. Each claim is the basis of one \
question. The user wants one topic written again, with all that is below it. The tree shows what \
it covers now. Go by its title, choose the topics below it anew, and write new claims for all of \
them. Keep an old claim only if nothing better can be asked.

- claims: those of the topic itself.
- below: all topics below it, in the order of the tree, each one directly before its own \
subtopics. A topic has no subtopics, or {SUBTOPICS[0]} to {SUBTOPICS[1]}. Give a topic subtopics \
only if there is enough to ask about each. level is 1 for a main topic of the tree, 2 for its \
subtopics, and so on; title is a few words.
- {CLAIMS[0]} to {CLAIMS[1]} claims for every topic, more for a topic with more in it. A topic \
with subtopics gets claims about its own core idea; what belongs to a subtopic goes there.
{TEXT_RULE}
- No claim says the same as another one, also not of the rest of the tree, which stays as it is. \
None is about lines that are left out of the interview. \
No topic covers what one in the rest of the tree covers.
{SOURCE_RULES}

The tree comes first in the material. {DATA_NOTE}"""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class TopicBelow(_Model):
    level: int
    title: str
    claims: list[ClaimAnswer]


class NewTopic(_Model):
    """What Claude answers. The levels make the tree, so that no id can be wrong."""

    claims: list[ClaimAnswer]
    below: list[TopicBelow]


class RegenerationRequest(_Model):
    version: str  # of the tree that the page shows
    topic: str  # its id


class Regeneration(_Model):
    """How far it is."""

    topic: str
    step: Literal["reading", "summarizing", "writing", "saving", "done", "failed"]
    error: str | None = None  # why it failed, written for the user


class Regenerator:
    """Runs in the event loop of the server, for one topic of each tree at a time."""

    def __init__(
        self, settings: Settings, models: ModelConfig, new_client: Callable[[], ModelClient]
    ) -> None:
        self._settings = settings
        self._models = models
        self._new_client = new_client
        self._latest: dict[str, Regeneration] = {}  # by the name of the tree
        self._running: dict[str, asyncio.Task[None]] = {}

    def latest(self, name: str) -> Regeneration | None:
        """The one that runs, or else the last one since the app was started."""
        return self._latest.get(name)

    async def start(self, name: str, wanted: RegenerationRequest) -> Regeneration:
        """Check what can be checked before Claude is asked, and go on in the background."""
        view = await asyncio.to_thread(read_tree, self._settings.content_dir, name)
        if wanted.version != view.version:
            raise TreeError(
                "The topic tree was changed somewhere else since this page read it. Load the page "
                "again and repeat it"
            )
        if view.problems:  # else the result could not be saved either
            listed = "".join(f"\n  {problem}" for problem in view.problems)
            raise EditRefused(f"Correct these problems of the topic tree first:{listed}")
        place = find_topic(view.tree, wanted.topic)
        if place is None:
            raise NoTree(f"There is no topic {wanted.topic!r} in this topic tree")
        # From here on nothing is awaited, so two requests cannot both get past this.
        if name in self._running:
            raise TreeError(
                f"Claude is writing topic {self._latest[name].topic} of this topic tree again. "
                "Wait until that is done"
            )
        state = self._latest[name] = Regeneration(topic=wanted.topic, step="reading")
        self._running[name] = asyncio.create_task(self._run(name, view.tree, place))
        return state

    async def stop(self) -> None:
        """For the end of the app: the sessions with Claude are closed, and nothing is saved.

        Only a tree that is being saved at that moment is saved to the end.
        """
        tasks = list(self._running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, name: str, tree: TopicTree, place: tuple[int, Topic]) -> None:
        start = time.perf_counter()
        id_ = place[1].id
        retries = 0
        new: Topic | None = None
        error_kind = "stopped"  # unless it ends in another way

        def at(step: Literal["summarizing", "writing", "saving"]) -> None:
            self._latest[name] = Regeneration(topic=id_, step=step)

        def failed(message: str, error: Exception) -> None:
            nonlocal error_kind
            error_kind = type(error).__name__
            self._latest[name] = Regeneration(topic=id_, step="failed", error=message)

        try:
            # A copy, so that all that Claude sees is of the same version (see ``summarize``).
            with tempfile.TemporaryDirectory(
                prefix="interviewer-", ignore_cleanup_errors=True
            ) as copy:
                modeler, question = await _to_its_end(
                    partial(self._prepare, name, tree, place, Path(copy))
                )
                if (task := asyncio.current_task()) and task.cancelling():
                    raise asyncio.CancelledError
                try:
                    at("summarizing")  # what has no summary yet, such as after a change of model
                    await modeler.summarize()
                    at("writing")
                    # Asked in any case: a saved answer is what the user does not want.
                    new = await modeler.ask(question())
                finally:
                    retries = modeler.retries
            at("saving")
            folder = self._settings.content_dir
            await _to_its_end(partial(save_topic, folder, name, tree, place, new))
            error_kind = ""
            self._latest[name] = Regeneration(topic=id_, step="done")
        except (CapReached, ConfigError, ContentError, ModelError, TreeError) as error:
            failed(str(error), error)
        except Exception as error:  # else the page would wait for ever
            failed("Something went wrong in the app. The topic tree is as it was", error)
        finally:
            del self._running[name]
            log_event(
                logging.ERROR if error_kind else logging.INFO,
                "tree.regenerate",
                name=name,
                topic=id_,
                topics=len(_branch(new)) if new else 0,
                retries=retries,
                seconds=round(time.perf_counter() - start, 3),
                error=error_kind or None,
            )

    def _prepare(
        self, name: str, tree: TopicTree, place: tuple[int, Topic], copy: Path
    ) -> tuple[Modeler, Callable[[], Question[NewTopic, Topic]]]:
        """What asks Claude, and the question, which can be put once the summaries are there."""
        workspace = self._settings.content_dir / name
        content = copy_content(workspace, copy)
        made_from = content_hash((file, text.encode()) for file, text in content)
        check_fits(tree, made_from, workspace / TREE_FILE)
        modeler = Modeler(
            self._new_client(), self._models, self._settings, workspace, copy, content
        )
        left_out = _left_out(tree, modeler.chunks)
        lines: Lines = {
            file: dict(enumerate(text.removesuffix("\n").split("\n"), start=1))
            for file, text in content
        }
        for source in left_out:
            for number in range(source.first_line, source.last_line + 1):
                lines[source.file].pop(number, None)
        # Only the parts that the topic is about. Claude can look the others up.
        modeler.chunks = [
            chunk
            for chunk in modeler.chunks
            if _is_about([place[1]], chunk)
            and any(span.first_line in lines[span.file] for span in chunk.spans)
        ]
        return modeler, partial(_question, modeler, tree, place, lines, left_out)


async def _to_its_end[Result](work: Callable[[], Result]) -> Result:
    """Do this in a thread, so that the server goes on.

    A thread cannot be stopped. So when the app ends meanwhile, this waits for it all the same:
    what it does is then either done or not begun.
    """
    thread = asyncio.create_task(asyncio.to_thread(work))
    try:
        return await asyncio.shield(thread)
    except asyncio.CancelledError:
        await asyncio.wait([thread])
        return thread.result()


def _branch(topic: Topic) -> list[Topic]:
    """The topic and all that are below it."""
    return [topic, *(other for subtopic in topic.subtopics for other in _branch(subtopic))]


def _left_out(tree: TopicTree, chunks: list[Chunk]) -> tuple[LineSource, ...]:
    """The lines that no new claim can be about.

    A tree built before R34a does not name them. Then they are those of all parts that no topic has
    a claim about: more than the plan left out, but none that it left out gets in.
    """
    if tree.left_out is not None:
        return tree.left_out
    return tuple(
        LineSource(**dict(span))
        for chunk in chunks
        if not _is_about(tree.topics, chunk)
        for span in chunk.spans
    )


def _is_about(topics: Iterable[Topic], chunk: Chunk) -> bool:
    sources = [
        claim.source for topic in topics for other in _branch(topic) for claim in other.claims
    ]
    return any(
        source.file == span.file
        and source.first_line <= span.last_line
        and span.first_line <= source.last_line
        for source in sources
        if isinstance(source, LineSource)  # the only kind that a tree without problems has
        for span in chunk.spans
    )


def _question(
    modeler: Modeler,
    tree: TopicTree,
    place: tuple[int, Topic],
    lines: Lines,
    left_out: tuple[LineSource, ...],
) -> Question[NewTopic, Topic]:
    level, topic = place
    settings = modeler.settings
    listed = "".join(
        f"{other.id} {other.title} (level {at})\n"
        + "".join(f"  - {claim.text}\n" for claim in other.claims)
        for at, other in tree.walk()
    )
    if left_out:
        listed += "\nLeft out of the interview, so no claim is about these lines:\n"
        listed += "".join(
            f"- {json.dumps(source.file, ensure_ascii=False)}, lines {source.first_line} to "
            f"{source.last_line}\n"
            for source in left_out
        )
    parts = modeler.material(range(1, len(modeler.chunks) + 1))
    others = sum(1 for _ in tree.walk()) - len(_branch(topic))
    most_below = max(0, settings.max_topics - others - 1)
    most_levels = max(level, settings.max_levels)
    return Question(
        what=f"new version of topic {topic.id}",
        event="tree.regenerate",
        form=NewTopic,
        system_prompt=SYSTEM_PROMPT,
        material=f"The tree:\n{listed}\nParts of the content that the topic is about:\n{parts}",
        task=(
            f"\n\nWrite topic {topic.id} again, which is at level {level}. At most {most_below} "
            f"topics below it, and none below level {most_levels}."
        ),
        read=partial(_read_topic, tree, place, lines, most_below, most_levels),
    )


def _read_topic(
    tree: TopicTree,
    place: tuple[int, Topic],
    lines: Lines,
    most_below: int,
    most_levels: int,
    answer: NewTopic,
) -> Topic:
    """The topic in place of the one in the tree, if the tree then keeps the rules."""
    level, old = place
    if len(answer.below) > most_below:
        raise Unusable(f"\n  {len(answer.below)} topics below it, must be at most {most_below}")
    branch = {topic.id for topic in _branch(old)}
    rest = [topic for _, topic in tree.walk() if topic.id not in branch]
    # The user can have moved topics and claims, so ids of this branch can be in use elsewhere.
    used = {topic.id for topic in rest} | {claim.id for topic in rest for claim in topic.claims}
    topics = {old.id: OutlineTopic(level=level, title=old.title, about="", parts=[])}
    claims = [TopicClaims(topic=old.id, claims=answer.claims)]
    titles: set[tuple[str, str]] = set()  # with the id of the topic above
    path = [old.id]  # to the last topic
    for topic in answer.below:
        if not level < topic.level <= min(level + len(path), most_levels):
            raise Unusable(
                f"\n  {topic.title!r}: level {topic.level} cannot follow level "
                f"{level + len(path) - 1}, and levels go from {level + 1} to {most_levels}"
            )
        path = path[: topic.level - level]
        title = (path[-1], normalized(topic.title))
        if not title[1] or title in titles:
            raise Unusable(f"\n  {topic.title!r}: a title is empty, or the same as one beside it")
        titles.add(title)
        path.append(next(_free_ids(f"{path[-1]}.", used | topics.keys())))
        topics[path[-1]] = OutlineTopic(level=topic.level, title=topic.title, about="", parts=[])
        claims.append(TopicClaims(topic=path[-1], claims=topic.claims))
    taken = {normalized(claim.text) for topic in rest for claim in topic.claims}
    pools, _ = read_claims(topics, lines, taken, BranchClaims(topics=claims))
    new = make_topic(
        old.id,
        topics,
        {
            id_: tuple(
                claim.model_copy(update={"id": free})
                for claim, free in zip(pool, _free_ids(f"{id_}-c", used), strict=False)
            )
            for id_, pool in pools.items()
        },
    )
    problems = shape_problems(with_topic(tree, new))
    if problems:
        raise Unusable("".join(f"\n  {node}: {what}" for node, what in problems))
    return new


def _free_ids(start: str, used: set[str]) -> Iterator[str]:
    return (f"{start}{number}" for number in count(1) if f"{start}{number}" not in used)
