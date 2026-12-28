"""Ingest (INGEST-1, INGEST-3): copy content into a workspace of its own, in its working form.

The working form of Markdown and plain text is the same text as UTF-8, with every line ending as
a line feed. Paths and line numbers stay those of the source, so that claims can point to them.
"""

import codecs
import hashlib
import json
import logging
import os
import tempfile
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from interviewer.logs import log_event

TEXT_SUFFIXES = (".md", ".markdown", ".txt")
MANIFEST_VERSION = 1


class ContentError(Exception):
    """The content cannot be used. The message is written for the user."""


@dataclass(frozen=True)
class IngestedFile:
    path: str  # relative to the source and to the workspace's "files", with forward slashes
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
    root = source.resolve()
    if not root.exists():
        raise ContentError(f"there is no file or folder {source}")
    content_dir.mkdir(parents=True, exist_ok=True)
    content_dir = content_dir.resolve()
    files: list[IngestedFile] = []
    skipped: list[tuple[str, str]] = []
    other_files = 0
    base = root if root.is_dir() else root.parent
    with tempfile.TemporaryDirectory(dir=content_dir, prefix="unfinished-") as unfinished:
        new_files = Path(unfinished, "files")
        for path, problem in _walk(root, content_dir):
            name = path.relative_to(base).as_posix()
            if not problem and path.suffix.lower() not in TEXT_SUFFIXES:
                other_files += 1
                continue
            text = b""
            if not problem:
                try:
                    text = _working_form(path.read_bytes())
                except OSError as error:
                    problem = f"cannot be read: {error.strerror}"
                except ValueError as error:
                    problem = str(error)
            if problem:
                skipped.append((name, problem))
                log_event(logging.INFO, "ingest.file", path=name, skipped=problem)
                continue
            target = new_files / name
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
        refreshed = workspace.exists()
        _publish(Path(unfinished), workspace, _manifest(root, files))
    return Ingest(workspace, refreshed, files, skipped, other_files)


def _workspace_name(root: Path) -> str:
    """The same for the same source every time, and another one for a folder of the same name."""
    digest = hashlib.sha256(os.path.normcase(root).encode("utf-8", "surrogatepass")).hexdigest()
    return f"{root.name or 'content'}-{digest[:8]}"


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
            # The real path of a link or a Windows junction is another one, maybe outside.
            if path.resolve() != path:
                yield path, "a link"
            else:
                inside.append(name)
        folders[:] = inside
        for name in sorted(names):
            if not name.startswith("."):
                path = here / name
                yield path, "" if path.resolve() == path else "a link"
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


def _publish(unfinished: Path, workspace: Path, manifest: str) -> None:
    """Replace only the files and the manifest, which goes last: without it nothing is complete."""
    new_manifest = unfinished / "manifest.json"
    new_manifest.write_text(manifest, "utf-8")
    workspace.mkdir(exist_ok=True)
    files = workspace / "files"
    if files.exists():
        # First, because Windows refuses it while a file is open. Then nothing has changed yet.
        files.rename(unfinished / "earlier")
    (workspace / "manifest.json").unlink(missing_ok=True)
    (unfinished / "files").rename(files)
    new_manifest.replace(workspace / "manifest.json")
