"""Ingest (INGEST-1 to INGEST-3): copy content into a workspace of its own, in its working form.

The working form of code, Markdown and plain text is the same text as UTF-8, with every line ending
as a line feed. Paths and line numbers stay those of the source, so that claims can point to them.
Code also gets a map of its symbols.
"""

import codecs
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import zlib
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path, PureWindowsPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from interviewer.code_map import LANGUAGES, Module, code_map, read_module
from interviewer.locks import LockError, one_at_a_time
from interviewer.logs import log_event

TEXT_SUFFIXES = (".md", ".markdown", ".txt")
MANIFEST_VERSION = 1
PUBLISHING_LOCK = "publishing.lock"  # beside the workspaces
# Folders that tools fill, in lower case. In a repository, git's ignore rules leave out the rest.
BUILD_FOLDERS = {
    *("__pycache__", "bower_components", "build", "dist", "htmlcov", "node_modules", "obj"),
    *("site-packages", "target", "venv"),
}
# How much the files read from one zip may unpack to. A small zip can hold far more than fits.
MAX_UNPACKED_BYTES = 200_000_000

# A file, or a folder that is left out: its path with forward slashes, why it is left out if it
# is, and how to read it.
_Entry = tuple[str, str, Callable[[], bytes]]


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
    modules: list[Module]  # the files that are code

    @property
    def symbols(self) -> int:
        return sum(len(module.symbols) for module in self.modules)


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
            modules=len(result.modules) if result else 0,
            symbols=result.symbols if result else 0,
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
    modules: list[Module] = []
    other_files = 0
    is_zip = root.is_file() and root.suffix.lower() == ".zip"
    entries = _unzip(root) if is_zip else _walk(root, content_dir)
    with tempfile.TemporaryDirectory(dir=content_dir, prefix="unfinished-") as unfinished:
        new = Path(unfinished, "source")
        for name, problem, read in entries:
            if not problem and not _is_read(name):
                other_files += 1
                continue
            readable = name.encode("utf-8", "replace").decode()
            if readable != name:  # git's list may write it in another way, so it could be private
                name, problem = readable, problem or "its name is not valid text"
            text = b""
            if not problem:
                try:
                    text = _working_form(read())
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
            if Path(name).suffix.lower() in LANGUAGES:
                modules.append(read_module(name, text, lines))
            log_event(logging.INFO, "ingest.file", path=name, bytes=len(text), lines=lines)
        if not files:
            reasons = "".join(f"\n  {name}: {reason}" for name, reason in skipped)
            raise ContentError(
                f"no text or code to read in {source} "
                f"(file types: {', '.join((*TEXT_SUFFIXES, *LANGUAGES))}){reasons}"
            )
        workspace = content_dir / _workspace_name(root)
        (new / "manifest.json").write_text(_manifest(root, files), "utf-8")
        if modules:
            (new / "code_map.md").write_text(code_map(modules), "utf-8")
        refreshed = _publish(new, workspace)
    return Ingest(workspace, refreshed, files, skipped, other_files, modules)


def _workspace_name(root: Path) -> str:
    """The same for the same source every time, and another one for a folder of the same name."""
    digest = hashlib.sha256(os.path.normcase(root).encode("utf-8", "surrogatepass")).hexdigest()
    return f"{root.name or 'content'}-{digest[:8]}"


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()  # a junction is a link of Windows


def _is_read(name: str) -> bool:
    suffix = Path(name).suffix.lower()
    return suffix in TEXT_SUFFIXES or suffix in LANGUAGES


def _is_hidden(part: str) -> bool:
    return part.startswith(".") and part not in (".", "..")


def _is_build_folder(name: str) -> bool:
    return name.lower() in BUILD_FOLDERS or name.lower().endswith(".egg-info")


def _walk(root: Path, content_dir: Path) -> Iterator[_Entry]:
    """Every file in a fixed order, and every folder that must be left out."""

    def entry(path: Path, problem: str) -> _Entry:
        return path.relative_to(root).as_posix(), problem, lambda: _read(path)

    if not root.is_dir():
        yield root.name, "", lambda: _read(root)
        return
    unreadable: list[OSError] = []
    ignored: set[Path] = set()
    for folder, folders, names in os.walk(root, onerror=unreadable.append):
        here = Path(folder)
        if here == root or ".git" in folders or ".git" in names:  # a repository in it has its own
            ignored |= _ignored_by_git(here)
        inside = []
        for name in sorted(folders):
            path = here / name
            if name.startswith(".") or path == content_dir:
                continue
            if _is_link(path):
                yield entry(path, "a link")
            elif path in ignored:
                yield entry(path, "ignored by git")
            elif _is_build_folder(name):
                yield entry(path, "build output")
            else:
                inside.append(name)
        folders[:] = inside
        for name in sorted(names):
            path = here / name
            if name.startswith("."):
                continue
            if _is_link(path):
                yield entry(path, "a link")
            else:
                yield entry(path, "ignored by git" if path in ignored and _is_read(name) else "")
    for error in unreadable:
        yield entry(Path(error.filename), f"cannot be read: {error.strerror}")


def _read(path: Path) -> bytes:
    if not path.is_file():  # reading a named pipe could wait forever
        raise ValueError("not a regular file")
    return path.read_bytes()


def _ignored_by_git(folder: Path) -> set[Path]:
    """The files and folders in it that git ignores. Those can be private, so git must answer."""
    places = [parent / ".git" for parent in (folder, *folder.parents)]
    if not any(git.is_file() or (git / "HEAD").exists() for git in places):
        return set()
    names = git_files(folder, "--others", "--ignored", "--exclude-standard", "--directory")
    # "./" is the folder itself, which was given on purpose.
    return {folder / name for name in names if name != "./"}


def git_files(folder: Path, *options: str) -> list[str]:
    """The files that git lists in a folder, relative to it."""
    # Without fsmonitor, because that setting of a repository can run a program.
    command = ["git", "-C", str(folder), "-c", "core.fsmonitor=false", "ls-files", "-z", *options]
    try:
        listed = subprocess.run(command, capture_output=True, check=True)
    except FileNotFoundError as error:
        raise ContentError("git is not installed, or not on the PATH") from error
    except subprocess.CalledProcessError as error:
        raise ContentError(
            f"cannot list the files of {folder} (is it a git repository?): "
            f"{error.stderr.decode('utf-8', 'replace').strip()}"
        ) from error
    return [name for name in listed.stdout.decode("utf-8", "replace").split("\0") if name]


def _unzip(file: Path) -> Iterator[_Entry]:
    """The same as _walk, for the files in a zip. Nothing is unpacked under a name it chose."""
    try:
        archive = ZipFile(file)
    except (BadZipFile, NotImplementedError, ValueError) as error:
        raise ContentError(f"{file} is not a zip file that can be read: {error}") from error
    with archive:
        left_out: set[str] = set()
        used_files: set[str] = set()  # in lower case: Windows does not tell capitals apart
        used_folders: set[str] = set()
        unpacked = 0
        for info in sorted(archive.infolist(), key=lambda info: info.filename):
            name = info.filename
            *folders, last = parts = name.split("/")
            if info.is_dir() or any(_is_hidden(part) for part in parts):
                continue
            build = next((i for i, part in enumerate(folders) if _is_build_folder(part)), None)
            if build is not None:
                name = "/".join(folders[: build + 1])
                if name not in left_out:
                    left_out.add(name)
                    yield name, "build output", bytes
                continue
            problem = ""
            if not _is_safe(name):
                problem = "its path is not safe to use"
            elif stat.S_ISLNK(info.external_attr >> 16):
                problem = "a link"
            elif _is_read(last):
                path = name.lower()
                parents = {path[: match.start()] for match in re.finditer("/", path)}
                if path in used_files | used_folders or parents & used_files:
                    problem = "another file or folder has the same path"
                else:
                    used_files.add(path)
                    used_folders |= parents
                unpacked += info.file_size
                if unpacked > MAX_UNPACKED_BYTES:
                    raise ContentError(
                        f"the text and code in {file} is more than "
                        f"{MAX_UNPACKED_BYTES // 1_000_000} MB"
                    )
            yield name, problem, partial(_read_zipped, archive, info)


def _is_safe(name: str) -> bool:
    """Whether it stays inside the workspace, and Windows can use it as it is."""
    parts = name.split("/")
    return not (
        any(part.endswith((".", " ")) or not part for part in parts)  # also "." and ".."
        or re.search(r'[\x00-\x1f<>:"\\|?*]', name)
        or any(PureWindowsPath(part).is_reserved() for part in parts)
    )


def _read_zipped(archive: ZipFile, info: ZipInfo) -> bytes:
    if info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
        raise ValueError("compressed in a way the app cannot read")
    try:
        with archive.open(info) as file:
            return file.read(info.file_size)  # never more, even if the zip lies about the size
    except (BadZipFile, EOFError, RuntimeError, zlib.error) as error:
        # A file with a password is a RuntimeError.
        raise ValueError(f"cannot be unpacked: {error}") from error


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


def copy_content(workspace: Path, folder: Path) -> list[tuple[str, str]]:
    """The path and the text of each file in a workspace, in the order they were read.

    All of one version, see ``_locked_files``. The folder gets a copy of them in "files", and of
    the code map. It holds no links, and stays as it is when an ingest replaces the source later.
    """
    symbols = workspace.resolve() / "source" / "code_map.md"  # there is none without code
    with _locked_files(workspace) as files:
        try:
            for name, data in files:
                copy = folder / "files" / name
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(data)
            if symbols.is_file() and symbols.resolve() == symbols:
                (folder / symbols.name).write_bytes(symbols.read_bytes())
        except OSError as error:
            raise ContentError(f"cannot copy the content: {error.strerror}") from error
    return [(name, data.decode("utf-8")) for name, data in files]


def content_hash(files: Iterable[tuple[str, bytes]]) -> str:
    """Of the path and the bytes of each file: the same for the same content."""
    hashes = sorted((name, hashlib.sha256(data).hexdigest()) for name, data in files)
    return hashlib.sha256(json.dumps(hashes).encode()).hexdigest()


@contextmanager
def locked_content(workspace: Path) -> Iterator[str]:
    """The hash of the content that a workspace has now. No ingest can replace it in here."""
    with _locked_files(workspace) as files:
        yield content_hash(files)


@contextmanager
def _locked_files(workspace: Path) -> Iterator[list[tuple[str, bytes]]]:
    """The path and the bytes of each file in a workspace, in the order they were read.

    All of one version: an ingest cannot replace them in here, and a changed file is refused.
    """
    workspace = workspace.resolve()
    source = workspace / "source"
    files = source / "files"
    try:
        # Else a lock file would be made beside just any folder.
        with one_at_a_time(workspace.parent / PUBLISHING_LOCK) if files.is_dir() else nullcontext():
            try:
                content = []
                manifest = json.loads((source / "manifest.json").read_text("utf-8"))
                if manifest["version"] != MANIFEST_VERSION:
                    raise ValueError("another version")
                for file in manifest["files"]:
                    path = (files / file["path"]).resolve()
                    if Path(file["path"]).is_absolute() or not path.is_relative_to(files):
                        raise ValueError("a path that leads out of the workspace")
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() != file["sha256"]:
                        raise ValueError("a file that was changed")
                    data.decode("utf-8")
                    content.append((file["path"], data))
            except (OSError, ValueError, KeyError, TypeError) as error:
                log_event(logging.ERROR, "content.load.failed", error=type(error).__name__)
                raise ContentError(
                    f"{workspace} is not a complete workspace, or a file in it was changed. Run "
                    "`interviewer ingest` on the content, and give the folder that it prints last"
                ) from error
            yield content
    except LockError as error:
        raise ContentError(str(error)) from error


def _publish(new: Path, workspace: Path) -> bool:
    """Put the new source folder in the place of the earlier one, and tell if there was one.

    Files and manifest are replaced together, as one folder. If that fails, the earlier folder
    goes back. If even that fails, it stays beside it as "earlier", and the next run puts it back.
    """
    with one_at_a_time(workspace.parent / PUBLISHING_LOCK):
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
