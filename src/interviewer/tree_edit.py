"""Reading and changing the topic trees of the workspaces (TOPIC-8), for the app's page.

The page sends a whole tree back, so one check covers every kind of change. The tree as it was
before is kept.
"""

import hashlib
import logging
import time
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from interviewer.ingest import ContentError, content_hash, locked_files
from interviewer.logs import log_event
from interviewer.summaries import save
from interviewer.tree import (
    DEFAULT_SHARES,
    LineSource,
    Topic,
    TopicTree,
    TreeError,
    check_fits,
    explain,
    level_shares,
    load_tree,
    normalized,
    shape_problems,
    topic_weights,
)

TREE_FILE = "topics.json"
EARLIER = "topic_versions"  # the folder of the trees as they were before each change


class NoTree(TreeError):
    """There is no such tree."""


class EditRefused(TreeError):
    """The changed tree breaks a rule. The message says which, for the user to correct it."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class TreeEdit(_Model):
    version: str  # of the tree that was changed
    tree: TopicTree


class TreeView(TreeEdit):
    problems: list[str]  # rules that the tree breaks, after a change by hand in the file
    weights: dict[str, float]  # the points of each topic by its id; empty without usable shares
    shares: tuple[float, ...]  # the points of each level: its own or the default; also empty then
    default_shares: dict[int, tuple[float, ...]]  # by the number of levels, where there are any


def read_request[Form: BaseModel](form: type[Form], what: str, data: bytes) -> Form:
    try:
        return form.model_validate_json(data)
    except ValidationError as error:
        log_event(logging.WARNING, "tree.edit.refused", problems=error.error_count())
        raise EditRefused(f"This is not {what}:{explain(error)}") from error


def tree_names(content_dir: Path) -> list[str]:
    """The names of the workspaces that have a topic tree.

    One that a link leads to is not listed: it can be anywhere on the computer.
    """
    files = content_dir.resolve().glob(f"*/{TREE_FILE}")
    return sorted(file.parent.name for file in files if file.resolve() == file)


def read_tree(content_dir: Path, name: str) -> TreeView:
    workspace = _workspace(content_dir, name)
    with locked_files(workspace) as files:
        return _read(workspace / TREE_FILE, files)


def read_usable_tree(content_dir: Path, name: str) -> TreeView:
    """The same, for asking about its claims. ``TreeError`` if something is wrong with the tree."""
    view = read_tree(content_dir, name)
    if view.problems:
        listed = "".join(f"\n  {problem}" for problem in view.problems)
        raise TreeError(f"The topic tree of {name} must be corrected first:{listed}")
    return view


def save_edit(content_dir: Path, name: str, edit: TreeEdit) -> TreeView:
    """Replace the tree with the changed one, if it was made from the tree that is there now."""
    start = time.perf_counter()

    def change(now: TreeView) -> TopicTree:
        if edit.version != now.version:
            log_event(logging.WARNING, "tree.edit.conflict", name=name)
            raise TreeError(
                "The topic tree was changed somewhere else since this page read it, so this "
                "change is not saved. Load the page again and repeat it"
            )
        return edit.tree

    view = _change(content_dir, name, "tree.edit", change)
    log_event(
        logging.INFO,
        "tree.edit",
        file=content_dir / name / TREE_FILE,
        topics=len(view.weights),
        needs_review=view.tree.needs_review,
        seconds=round(time.perf_counter() - start, 3),
    )
    return view


def save_topic(
    content_dir: Path, name: str, given: TopicTree, before: tuple[int, Topic], new: Topic
) -> TreeView:
    """Put a topic that was written again in its place, in the tree as it is now.

    ``given``: the tree that Claude got. ``before``: the topic in it, with its level. Changes to
    other topics since are kept.
    """

    def change(now: TreeView) -> TopicTree:
        # Also if the topic itself is the same in both: its new lines were checked against these.
        if (now.tree.content_hash, now.tree.left_out) != (given.content_hash, given.left_out):
            log_event(logging.WARNING, "tree.regenerate.conflict", name=name)
            raise TreeError(
                f"The topic tree was replaced by another one while Claude wrote topic {new.id} "
                "again, so the new one is not saved"
            )
        found = find_topic(now.tree, new.id)
        if found is None or _what_claude_saw(*found) != _what_claude_saw(*before):
            log_event(logging.WARNING, "tree.regenerate.conflict", name=name)
            raise TreeError(
                f"Topic {new.id} was changed while Claude wrote it again, so the new one is not "
                "saved, and your change is kept"
            )
        return with_topic(now.tree, new)

    return _change(content_dir, name, "tree.regenerate", change)


def _what_claude_saw(level: int, topic: Topic) -> tuple[object, ...]:
    """Not the importance: that can be changed meanwhile, and stays."""
    return level, topic.title, topic.claims, topic.subtopics


def find_topic(tree: TopicTree, id_: str) -> tuple[int, Topic] | None:
    """The topic with its level."""
    return next((found for found in tree.walk() if found[1].id == id_), None)


def with_topic(tree: TopicTree, new: Topic) -> TopicTree:
    """The tree with the claims and subtopics of this topic in place of those it has.

    What the user has set, such as its importance, stays. The tree is to be reviewed again.
    """

    def put[T: Topic](topics: tuple[T, ...]) -> tuple[T, ...]:
        return tuple(
            topic.model_copy(
                update={"claims": new.claims, "subtopics": new.subtopics}
                if topic.id == new.id
                else {"subtopics": put(topic.subtopics)}
            )
            for topic in topics
        )

    changed = tree.model_copy(update={"topics": put(tree.topics), "needs_review": True})
    return _with_fitting_shares(changed, tree)


def _with_fitting_shares(tree: TopicTree, before: TopicTree) -> TopicTree:
    """Propose the default shares again if the old ones are for another number of levels."""
    if tree.depth() == before.depth() or tree.level_shares != before.level_shares:
        return tree
    return tree.model_copy(update={"level_shares": DEFAULT_SHARES.get(tree.depth())})


def _change(
    content_dir: Path, name: str, event: str, change: Callable[[TreeView], TopicTree]
) -> TreeView:
    """Save what ``change`` makes of the tree that is there now, if it keeps all the rules."""
    workspace = _workspace(content_dir, name)
    file = workspace / TREE_FILE
    # The lock also keeps two changes apart.
    with locked_files(workspace) as files:
        now = _read(file, files)
        # What it was made from is not the page's to say.
        tree = change(now).model_copy(
            update={"content_hash": now.tree.content_hash, "left_out": now.tree.left_out}
        )
        tree = _with_fitting_shares(tree, now.tree)
        problems = _problems(tree, files)
        if problems:
            log_event(logging.WARNING, f"{event}.refused", problems=len(problems))
            listed = "".join(f"\n  {problem}" for problem in problems)
            raise EditRefused(f"The change is not saved:{listed}")
        try:
            _keep(file)
            save(tree.model_dump_json(indent=2, exclude_none=True), file)
        except OSError as error:
            log_event(logging.ERROR, f"{event}.failed", file=file, error=error.strerror)
            raise ContentError(f"cannot write in {workspace}: {error.strerror}") from error
        return _read(file, files)


def _workspace(content_dir: Path, name: str) -> Path:
    # Only a name from the list, so that none can lead to another folder.
    if name not in tree_names(content_dir):
        raise NoTree(f"There is no topic tree {name!r}. `interviewer topics build` makes one")
    return content_dir.resolve() / name


def _read(file: Path, files: list[tuple[str, bytes]]) -> TreeView:
    try:
        # Before the tree: if an editor saves in between, a change to this version is refused.
        version = hashlib.sha256(file.read_bytes()).hexdigest()
    except OSError as error:
        raise TreeError(f"cannot read {file}: {error.strerror}") from error
    tree = load_tree(file)
    check_fits(tree, content_hash(files), file)
    try:
        shares = level_shares(tree)
        weights = {weight.topic.id: weight.points for weight in topic_weights(tree)}
    except TreeError:  # it is among the problems
        shares, weights = (), {}
    return TreeView(
        version=version,
        tree=tree,
        problems=_problems(tree, files),
        weights=weights,
        shares=shares,
        default_shares=DEFAULT_SHARES,
    )


def _problems(tree: TopicTree, files: list[tuple[str, bytes]]) -> list[str]:
    """The shape rules that it breaks, and the claims that are repeated or lead to no text."""
    problems = [f"{node}: {what}" for node, what in shape_problems(tree)]
    lines = {name: data.decode().removesuffix("\n").split("\n") for name, data in files}
    seen: dict[str, str] = {}  # the id of the first claim with a text
    for claim in (claim for _, topic in tree.walk() for claim in topic.claims):
        first = seen.setdefault(normalized(claim.text), claim.id)
        if first != claim.id:  # one used twice is a problem of the shape
            problems.append(f"{claim.id}: says the same as {first}")
        source = claim.source
        if not isinstance(source, LineSource):  # no content that is read so far has pages or times
            problems.append(f"{claim.id}: its source must be lines of a file")
            continue
        of_file = lines.get(source.file, [])
        named = of_file[source.first_line - 1 : source.last_line]
        if source.last_line > len(of_file) or not any(line.strip() for line in named):
            problems.append(
                f"{claim.id}: {source.file} has no text at lines {source.first_line} to "
                f"{source.last_line}"
            )
    return problems


def _keep(file: Path) -> None:
    folder = file.with_name(EARLIER)
    if folder.resolve() != folder:
        log_event(logging.ERROR, "tree.keep.failed", file=file, error="a link")
        raise ContentError(f"{folder} is a link to another place, so the change is not saved")
    folder.mkdir(exist_ok=True)
    numbers = [int(old.stem) for old in folder.glob("*.json") if old.stem.isdecimal()]
    (folder / f"{max(numbers, default=0) + 1:04}.json").write_bytes(file.read_bytes())
