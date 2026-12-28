"""Reading and changing the topic trees of the workspaces (TOPIC-8), for the app's page.

The page sends a whole tree back, so one check covers every kind of change. The tree as it was
before is kept.
"""

import hashlib
import logging
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from interviewer.ingest import ContentError, content_hash, locked_files
from interviewer.logs import log_event
from interviewer.summaries import save
from interviewer.tree import (
    DEFAULT_SHARES,
    LineSource,
    TopicTree,
    TreeError,
    check_fits,
    explain,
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


def read_edit(data: bytes) -> TreeEdit:
    try:
        return TreeEdit.model_validate_json(data)
    except ValidationError as error:
        log_event(logging.WARNING, "tree.edit.refused", problems=error.error_count())
        raise EditRefused(f"This is not a topic tree:{explain(error)}") from error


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


def save_edit(content_dir: Path, name: str, edit: TreeEdit) -> TreeView:
    """Replace the tree with the changed one, if it was made from the tree that is there now."""
    start = time.perf_counter()
    workspace = _workspace(content_dir, name)
    file = workspace / TREE_FILE
    # The lock also keeps two changes apart.
    with locked_files(workspace) as files:
        now = _read(file, files)
        if edit.version != now.version:
            log_event(logging.WARNING, "tree.edit.conflict", file=file)
            raise TreeError(
                "The topic tree was changed somewhere else since this page read it, so this "
                "change is not saved. Load the page again and repeat it"
            )
        # What it was made from is not the page's to say.
        tree = edit.tree.model_copy(update={"content_hash": now.tree.content_hash})
        if tree.depth() != now.tree.depth() and tree.level_shares == now.tree.level_shares:
            # The old shares are for another number of levels: propose the default again.
            tree = tree.model_copy(update={"level_shares": DEFAULT_SHARES.get(tree.depth())})
        problems = _problems(tree, files)
        if problems:
            log_event(logging.WARNING, "tree.edit.refused", problems=len(problems))
            listed = "".join(f"\n  {problem}" for problem in problems)
            raise EditRefused(f"The change is not saved:{listed}")
        try:
            _keep(file)
            save(tree.model_dump_json(indent=2, exclude_none=True), file)
        except OSError as error:
            log_event(logging.ERROR, "tree.edit.failed", file=file, error=error.strerror)
            raise ContentError(f"cannot write in {workspace}: {error.strerror}") from error
        view = _read(file, files)
    log_event(
        logging.INFO,
        "tree.edit",
        file=file,
        topics=len(view.weights),
        needs_review=tree.needs_review,
        seconds=round(time.perf_counter() - start, 3),
    )
    return view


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
        weights = {weight.topic.id: weight.points for weight in topic_weights(tree)}
    except TreeError:  # it is among the problems
        weights = {}
    return TreeView(version=version, tree=tree, problems=_problems(tree, files), weights=weights)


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
        log_event(logging.ERROR, "tree.edit.failed", file=file, error="a link")
        raise ContentError(f"{folder} is a link to another place, so the change is not saved")
    folder.mkdir(exist_ok=True)
    numbers = [int(old.stem) for old in folder.glob("*.json") if old.stem.isdecimal()]
    (folder / f"{max(numbers, default=0) + 1:04}.json").write_bytes(file.read_bytes())
