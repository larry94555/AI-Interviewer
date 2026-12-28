"""Ingest (INGEST-1, INGEST-3): copy content into a workspace of its own, in its working form.

The working form of Markdown and plain text is the same text as UTF-8, with every line ending as
a line feed. Paths and line numbers stay those of the source, so that claims can point to them.
"""

import codecs
import hashlib
import json
import logging
import os
import shutil
import tempfile
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from interviewer.locks import LockError, one_at_a_time
from interviewer.logs import log_event

TEXT_SUFFIXES = (".md", ".markdown", ".txt")
MANIFEST_VERSION = 1


class ContentError(Exception):
    """The content cannot be used. The message is written for the user."""


@dataclass(frozen=True)
class IngestedFile:
    path: str  # relative to the source and to "source/files" in the workspace, with forward slashes
    bytes: int  # these three are of the working form
    lines: int
    sha256: str


@dataclass(frozen=True)
class Ingest:
    workspace: Path
    refreshed: bool  # the workspace was there already
    files: list[IngestedFile]
    skipped: list[tuple[str, str]]  # path and reason
    other_files: int  # of types that are not read


def ingest(source: Path, content_dir: Path) -> Ingest:
    """Create the workspace of a folder or a single file, or bring it up to date."""
    start = time.perf_counter()
    log_event(logging.INFO, "ingest.start", source=source)
    result = None
    try:
        result = _ingest(source, content_dir)
        return result
    except LockError as error:
        raise ContentError(str(error)) from error
    except OSError as error:
        where = error.filename2 or error.filename or content_dir
        raise ContentError(f"cannot read or write {where}: {error.strerror}") from error
    finally:
        log_event(
            logging.INFO if result else logging.ERROR,
            "ingest.end",
            source=source,
            workspace=result and result.workspace,
            files=len(result.files) if result else 0,
            skipped=len(result.skipped) if result else 0,
            seconds=round(time.perf_counter() - start, 3),
            finished=result is not None,
        )


def _ingest(source: Path, content_dir: Path) -> Ingest:
    if _is_link(source):
        raise ContentError(f"{source} is a link: give the file or folder it leads to")
    if not source.exists():
        raise ContentError(f"there is no file or folder {source}")
    root = source.resolve()
    content_dir = content_dir.resolve()
    if root.is_relative_to(content_dir):
        raise ContentError(f"{source} is in the app's own folder {content_dir}: give the original")
    content_dir.mkdir(parents=True, exist_ok=True)
    files: list[IngestedFile] = []
    skipped: list[tuple[str, str]] = []
    other_files = 0
    base = root if root.is_dir() else root.parent
    with tempfile.TemporaryDirectory(dir=content_dir, prefix="unfinished-") as unfinished:
        new = Path(unfinished, "source")
        for path, problem in _walk(root, content_dir):
            name = path.relative_to(base).as_posix()
            if not problem and path.suffix.lower() not in TEXT_SUFFIXES:
                other_files += 1
                continue
            text = b""
            if not problem:
                try:
                    if not path.is_file():  # reading a named pipe could wait forever
                        raise ValueError("not a regular file")
                    text = _working_form(path.read_bytes())
                except OSError as error:
                    problem = f"cannot be read: {error.strerror}"
                except ValueError as error:
                    problem = str(error)
            if problem:
                skipped.append((name, problem))
                log_event(logging.INFO, "ingest.file", path=name, skipped=problem)
                continue
            target = new / "files" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text)
            lines = text.count(b"\n") + (not text.endswith(b"\n"))
            files.append(IngestedFile(name, len(text), lines, hashlib.sha256(text).hexdigest()))
            log_event(logging.INFO, "ingest.file", path=name, bytes=len(text), lines=lines)
        if not files:
            reasons = "".join(f"\n  {name}: {reason}" for name, reason in skipped)
            raise ContentError(
                f"no text to read in {source} (file types: {', '.join(TEXT_SUFFIXES)}){reasons}"
            )
        workspace = content_dir / _workspace_name(root)
        (new / "manifest.json").write_text(_manifest(root, files), "utf-8")
        refreshed = _publish(new, workspace)
    return Ingest(workspace, refreshed, files, skipped, other_files)


def _workspace_name(root: Path) -> str:
    """The same for the same source every time, and another one for a folder of the same name."""
    digest = hashlib.sha256(os.path.normcase(root).encode("utf-8", "surrogatepass")).hexdigest()
    return f"{root.name or 'content'}-{digest[:8]}"


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()  # a junction is a link of Windows


def _walk(root: Path, content_dir: Path) -> Iterator[tuple[Path, str]]:
    """Every file in a fixed order, with the reason if it, or a folder, must be left out."""
    if not root.is_dir():
        yield root, ""
        return
    unreadable: list[OSError] = []
    for folder, folders, names in os.walk(root, onerror=unreadable.append):
        here = Path(folder)
        inside = []
        for name in sorted(folders):
            path = here / name
            if name.startswith(".") or path == content_dir:
                continue
            if _is_link(path):
                yield path, "a link"
            else:
                inside.append(name)
        folders[:] = inside
        for name in sorted(names):
            if not name.startswith("."):
                path = here / name
                yield path, "a link" if _is_link(path) else ""
    for error in unreadable:
        yield Path(error.filename), f"cannot be read: {error.strerror}"


def _working_form(data: bytes) -> bytes:
    # Windows PowerShell 5.1 writes UTF-16 by default, always with a byte order mark.
    utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    try:
        text = data.decode("utf-16" if utf16 else "utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("not saved as UTF-8 text") from error
    if "\0" in text:
        raise ValueError("not a text file")
    if not text.strip():
        raise ValueError("empty")
    return text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def _manifest(root: Path, files: list[IngestedFile]) -> str:
    manifest = {
        "version": MANIFEST_VERSION,
        "source": str(root),
        "ingested_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "files": [asdict(file) for file in files],
    }
    return json.dumps(manifest, indent=2) + "\n"


def _publish(new: Path, workspace: Path) -> bool:
    """Put the new source folder in the place of the earlier one, and tell if there was one.

    Files and manifest are replaced together, as one folder. If that fails, the earlier folder
    goes back. If even that fails, it stays beside it as "earlier", and the next run puts it back.
    """
    with one_at_a_time(workspace.parent / "publishing.lock"):
        workspace.mkdir(exist_ok=True)
        current, earlier = workspace / "source", workspace / "earlier"
        if current.exists():
            shutil.rmtree(earlier, ignore_errors=True)  # left over from a run that did succeed
        elif earlier.exists():
            earlier.rename(current)
        refreshed = current.exists()
        if refreshed:
            current.rename(earlier)  # Windows refuses it while a file in it is open
        try:
            new.rename(current)
        except OSError:
            if refreshed:
                earlier.rename(current)
            raise
        shutil.rmtree(earlier, ignore_errors=True)
        return refreshed
