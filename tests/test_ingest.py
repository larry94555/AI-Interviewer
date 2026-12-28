import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_BZIP2, ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from interviewer.cli import main
from interviewer.ingest import ContentError, ingest
from interviewer.locks import one_at_a_time


def _link(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("Windows allows links only in developer mode")


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    folder = tmp_path / "docs"
    (folder / "guide").mkdir(parents=True)
    (folder / "intro.md").write_bytes(b"# Intro\r\n\r\nHello\r\n")
    (folder / "guide" / "Setup.TXT").write_bytes(b"one\ntwo")
    return folder


@pytest.fixture
def content_dir(tmp_path: Path) -> Path:
    return tmp_path / "content"


def test_files_keep_their_paths_and_line_numbers(docs: Path, content_dir: Path) -> None:
    result = ingest(docs, content_dir)
    assert not result.refreshed
    assert [(file.path, file.lines) for file in result.files] == [
        ("intro.md", 3),
        ("guide/Setup.TXT", 2),
    ]
    copied = (result.workspace / "source" / "files" / "intro.md").read_bytes()
    assert copied == b"# Intro\n\nHello\n"
    manifest = json.loads((result.workspace / "source" / "manifest.json").read_text("utf-8"))
    assert (manifest["version"], manifest["source"]) == (1, str(docs.resolve()))
    assert manifest["files"][0] == {
        "path": "intro.md",
        "bytes": len(copied),
        "lines": 3,
        "sha256": hashlib.sha256(copied).hexdigest(),
    }
    assert (docs / "intro.md").read_bytes() == b"# Intro\r\n\r\nHello\r\n"


def test_refresh_replaces_the_files_and_keeps_the_rest(docs: Path, content_dir: Path) -> None:
    workspace = ingest(docs, content_dir).workspace
    (workspace / "topics.json").write_text("{}")  # as a later step will add
    (docs / "intro.md").unlink()
    (docs / "new.markdown").write_text("New")
    result = ingest(docs, content_dir)
    assert (result.workspace, result.refreshed) == (workspace, True)
    assert not (workspace / "source" / "files" / "intro.md").exists()
    assert (workspace / "source" / "files" / "new.markdown").read_text() == "New"
    assert (workspace / "topics.json").exists()
    assert set(content_dir.iterdir()) == {workspace, content_dir / "publishing.lock"}
    assert {path.name for path in workspace.iterdir()} == {"source", "topics.json"}


def test_folders_of_the_same_name_get_their_own_workspace(docs: Path, content_dir: Path) -> None:
    other = docs / "guide" / "docs"
    other.mkdir()
    (other / "a.md").write_text("A")
    assert ingest(docs, content_dir).workspace != ingest(other, content_dir).workspace


@pytest.mark.parametrize("data_folder_in_source", [False, True])
def test_a_single_file(docs: Path, content_dir: Path, data_folder_in_source: bool) -> None:
    folder = docs / "content" if data_folder_in_source else content_dir
    result = ingest(docs / "intro.md", folder)
    assert [file.path for file in result.files] == ["intro.md"]
    if data_folder_in_source:  # the workspaces themselves are never read as content
        assert len(ingest(docs, folder).files) == 2


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("\ufeffcafé".encode(), "café"),
        ("a\r\ncafé".encode("utf-16"), "a\ncafé"),
        (b"\xfe\xff" + "café".encode("utf-16-be"), "café"),
        (b"old\rmac", "old\nmac"),
    ],
)
def test_encodings_and_line_endings(
    docs: Path, content_dir: Path, data: bytes, expected: str
) -> None:
    (docs / "intro.md").write_bytes(data)
    workspace = ingest(docs, content_dir).workspace
    assert (workspace / "source" / "files" / "intro.md").read_bytes() == expected.encode()


def test_what_cannot_be_used_is_skipped_with_the_reason(docs: Path, content_dir: Path) -> None:
    (docs / "latin.txt").write_bytes("café".encode("cp1252"))
    (docs / "binary.txt").write_bytes(b"a\0b")
    (docs / "blank.md").write_text(" \n")
    (docs / "image.png").write_bytes(b"\x89PNG")
    (docs / ".git").mkdir()
    (docs / ".git" / "hidden.md").write_text("hidden")
    result = ingest(docs, content_dir)
    assert len(result.files) == 2
    assert result.skipped == [
        ("binary.txt", "not a text file"),
        ("blank.md", "empty"),
        ("latin.txt", "not saved as UTF-8 text"),
    ]
    assert result.other_files == 1


def test_links_are_never_followed(docs: Path, content_dir: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("secret")
    _link(docs / "file.md", outside / "secret.md")
    _link(docs / "folder", outside)
    _link(docs / "cycle.md", docs / "cycle.md")
    result = ingest(docs, content_dir)
    assert len(result.files) == 2
    assert result.skipped == [
        ("folder", "a link"),
        ("cycle.md", "a link"),
        ("file.md", "a link"),
    ]


def test_unreadable_files_and_folders_are_skipped(
    docs: Path, content_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read_bytes, scandir = Path.read_bytes, os.scandir

    def no_reading(path: Path) -> bytes:
        if path.name == "locked.md":
            raise PermissionError(13, "Permission denied", str(path))
        return read_bytes(path)

    def no_listing(path: str | int) -> object:
        if str(path).endswith("guide"):
            raise PermissionError(13, "Permission denied", str(path))
        return scandir(path)

    (docs / "locked.md").write_text("locked")
    monkeypatch.setattr(Path, "read_bytes", no_reading)
    monkeypatch.setattr(os, "scandir", no_listing)
    result = ingest(docs, content_dir)
    assert [file.path for file in result.files] == ["intro.md"]
    reason = "cannot be read: Permission denied"
    assert result.skipped == [("locked.md", reason), ("guide", reason)]


@pytest.mark.parametrize("failing", ["source", "earlier", "both"])
def test_a_failed_refresh_keeps_the_earlier_workspace(
    docs: Path, content_dir: Path, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    """Fails to move the earlier folder away, to move the new one in, or also to undo that."""
    workspace = ingest(docs, content_dir).workspace
    manifest = (workspace / "source" / "manifest.json").read_text("utf-8")
    (docs / "intro.md").write_text("changed")
    rename = Path.rename

    def refuse(path: Path, target: Path) -> Path:
        moving_away = target.name == "earlier"
        if moving_away if failing == "source" else not moving_away:
            if failing == "both" or path.name != "earlier":
                raise PermissionError(13, "Permission denied", str(path), None, str(target))
        return rename(path, target)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "rename", refuse)
        with pytest.raises(ContentError, match="cannot read or write .*Permission denied"):
            ingest(docs, content_dir)
    kept = workspace / ("earlier" if failing == "both" else "source")
    assert [path.name for path in workspace.iterdir()] == [kept.name]
    assert (kept / "manifest.json").read_text("utf-8") == manifest
    assert (kept / "files" / "intro.md").read_bytes() == b"# Intro\n\nHello\n"

    result = ingest(docs, content_dir)
    assert result.refreshed
    assert [path.name for path in workspace.iterdir()] == ["source"]
    assert (workspace / "source" / "files" / "intro.md").read_text() == "changed"


def test_two_runs_take_turns(
    docs: Path, content_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = ingest(docs, content_dir).workspace
    monkeypatch.setattr("interviewer.locks.LOCK_SECONDS", 0)
    with one_at_a_time(content_dir / "publishing.lock"):
        with pytest.raises(ContentError, match="cannot lock .*publishing.lock"):
            ingest(docs, content_dir)
    assert (workspace / "source" / "manifest.json").exists()


def test_a_link_given_as_the_source_is_refused(docs: Path, content_dir: Path) -> None:
    links = [(docs / "intro.md", "linked.md"), (docs, "linked"), (docs / "gone", "dangling.md")]
    for target, name in links:
        link = docs.parent / name
        _link(link, target)
        with pytest.raises(ContentError, match="is a link"):
            ingest(link, content_dir)
    assert not content_dir.exists()


def test_a_junction_is_a_link(
    docs: Path, content_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "is_junction", lambda path: path.name == "guide")
    assert ingest(docs, content_dir).skipped == [("guide", "a link")]
    with pytest.raises(ContentError, match="is a link"):
        ingest(docs / "guide", content_dir)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no named pipes in folders")
def test_a_named_pipe_is_never_read(docs: Path, content_dir: Path) -> None:
    if sys.platform != "win32":  # for the type check on Windows, which does not know the skip
        os.mkfifo(docs / "pipe.txt")
    assert ingest(docs, content_dir).skipped == [("pipe.txt", "not a regular file")]
    with pytest.raises(ContentError, match="not a regular file"):
        ingest(docs / "pipe.txt", content_dir)


def test_the_apps_own_folder_is_refused(docs: Path, content_dir: Path) -> None:
    workspace = ingest(docs, content_dir).workspace
    before = sorted(content_dir.rglob("*"))
    for source in (content_dir, workspace, workspace / "source" / "files" / "intro.md"):
        with pytest.raises(ContentError, match="the app's own folder"):
            ingest(source, content_dir)
    assert sorted(content_dir.rglob("*")) == before


def test_nothing_to_read_keeps_the_earlier_workspace(docs: Path, content_dir: Path) -> None:
    workspace = ingest(docs, content_dir).workspace
    (docs / "intro.md").write_text("")
    (docs / "guide" / "Setup.TXT").unlink()
    with pytest.raises(ContentError, match=r"(?s)no text or code to read in .*intro\.md: empty"):
        ingest(docs, content_dir)
    assert (workspace / "source" / "files" / "intro.md").exists()


def test_the_command_prints_the_files_and_logs(
    docs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (docs / "image.png").write_bytes(b"\x89PNG")
    (docs / "blank.md").write_text("")
    assert main(["ingest", "docs"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].split() == ["3", "15", "intro.md"]
    assert lines[2].split() == ["2", "7", "guide/Setup.TXT"]
    assert lines[3].split() == ["5", "22", "Total,", "files:", "2"]
    assert lines[4:6] == ["Skipped blank.md: empty", "Skipped files of other types: 1"]
    assert lines[6].startswith("Created workspace: ")
    assert main(["ingest", "docs"]) == 0
    assert "Refreshed workspace: " in capsys.readouterr().out

    data_dir = tmp_path / "ai-interviewer-data"
    log = (data_dir / "logs" / "interviewer.log").read_text("utf-8")
    events = [json.loads(line) for line in log.splitlines()]
    first = [event for event in events if event["event"].startswith("ingest.")][:5]
    assert [event["event"] for event in first] == [
        "ingest.start",
        "ingest.file",
        "ingest.file",
        "ingest.file",
        "ingest.end",
    ]
    assert (first[-1]["files"], first[-1]["skipped"], first[-1]["finished"]) == (2, 1, True)
    assert "Hello" not in log


def test_a_missing_folder_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["ingest", "nowhere"]) == 1
    assert "there is no file or folder nowhere" in capsys.readouterr().err


def test_code_is_read_and_gets_a_map(
    docs: Path, content_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (docs / "app.py").write_bytes(b"import os\r\n\r\ndef run() -> None:\r\n    pass\r\n")
    result = ingest(docs, content_dir)
    code_map = result.workspace / "source" / "code_map.md"
    assert (result.workspace / "source" / "files" / "app.py").exists()
    assert "## `app.py`\n\nPython, lines: 4\n\n```\n     3  def run() -> None\n```\n" in (
        code_map.read_text("utf-8")
    )
    assert "intro.md" not in code_map.read_text("utf-8")
    assert main(["ingest", "docs"]) == 0
    assert "code_map.md (files: 1, symbols: 1)" in capsys.readouterr().out

    (docs / "app.py").unlink()  # with no code left, there is no map either
    ingest(docs, content_dir)
    assert not code_map.exists()


def test_build_output_is_left_out(docs: Path, content_dir: Path) -> None:
    for folder in ("node_modules", "guide/Build", "app.egg-info"):
        (docs / folder).mkdir()
        (docs / folder / "made.js").write_text("made()")
    result = ingest(docs, content_dir)
    assert len(result.files) == 2
    assert result.skipped == [
        ("app.egg-info", "build output"),
        ("node_modules", "build output"),
        ("guide/Build", "build output"),
    ]


def test_what_git_ignores_is_left_out(docs: Path, content_dir: Path) -> None:
    """Also when the folder is only a part of the repository, or holds another one."""
    for repository, ignored in ((docs.parent, "secret.py"), (docs / "guide", "private/")):
        subprocess.run(["git", "init", "-q", str(repository)], check=True)
        (repository / ".gitignore").write_text(f"{ignored}\n*.png\n")
    (docs / "secret.py").write_text("KEY = 1")
    (docs / "image.png").write_bytes(b"\x89PNG")
    (docs / "guide" / "private").mkdir()
    (docs / "guide" / "private" / "a.md").write_text("private")
    result = ingest(docs, content_dir)
    assert len(result.files) == 2
    assert result.skipped == [
        ("secret.py", "ignored by git"),
        ("guide/private", "ignored by git"),
    ]
    assert result.other_files == 1
    # One that is given by itself was meant.
    assert len(ingest(docs / "guide" / "private", content_dir).files) == 1


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux allows any bytes in a name")
def test_a_name_that_is_not_text_is_left_out(docs: Path, content_dir: Path) -> None:
    """Git's list and the folder may write such a name differently, so nothing is taken on trust."""
    subprocess.run(["git", "init", "-q", str(docs)], check=True)
    (docs / ".gitignore").write_text("secret*\n")
    (docs / os.fsdecode(b"secret-\xff.py")).write_text("KEY = 1")
    (docs / os.fsdecode(b"secret-\xfe")).mkdir()
    (docs / os.fsdecode(b"secret-\xfe") / "a.py").write_text("KEY = 1")
    result = ingest(docs, content_dir)
    assert len(result.files) == 2
    reason = "its name is not valid text"
    assert result.skipped == [("secret-?.py", reason), ("secret-?/a.py", reason)]


def test_when_git_cannot_tell_nothing_is_read(
    docs: Path, content_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(docs)], check=True)
    (docs / ".git" / "config").write_text("[broken")
    with pytest.raises(ContentError, match="cannot list the files of"):
        ingest(docs, content_dir)
    monkeypatch.setenv("PATH", "")
    with pytest.raises(ContentError, match="git is not installed"):
        ingest(docs, content_dir)


def test_a_zip_is_read_like_a_folder(docs: Path, content_dir: Path) -> None:
    file = docs.parent / "repo.ZIP"
    with ZipFile(file, "w", ZIP_DEFLATED) as archive:
        archive.mkdir("repo")
        archive.writestr("repo/src/app.py", "def run():\r\n    pass\r\n")
        archive.writestr("repo/README.md", "Read me")
        archive.writestr("repo/logo.png", b"\x89PNG")
        archive.writestr("repo/blank.md", "")
        archive.writestr("repo/.git/hidden.md", "hidden")
        archive.writestr("repo/node_modules/a/one.js", "one()")
        archive.writestr("repo/node_modules/b/two.js", "two()")
    result = ingest(file, content_dir)
    assert result.workspace.name.startswith("repo.ZIP-")
    assert [entry.path for entry in result.files] == ["repo/README.md", "repo/src/app.py"]
    copied = result.workspace / "source" / "files" / "repo" / "src" / "app.py"
    assert copied.read_bytes() == b"def run():\n    pass\n"
    assert (result.symbols, result.other_files) == (1, 1)
    assert result.skipped == [("repo/blank.md", "empty"), ("repo/node_modules", "build output")]
    assert ingest(file, content_dir).refreshed


def test_a_zip_cannot_write_outside_the_workspace(docs: Path, content_dir: Path) -> None:
    unsafe = [
        "../up.md",
        "/root.md",
        "C:/drive.md",
        "a/../../b.md",
        "a\\..\\..\\b.md",
        "CON.md",
        "NUL/a.md",
        "dot./a.md",
    ]
    file = docs.parent / "repo.zip"
    with ZipFile(file, "w") as archive:
        archive.writestr("good.md", "good")
        archive.writestr("GOOD.md", "again")
        for name in unsafe:
            info = ZipInfo("x")
            info.filename = name  # as it is, because ZipInfo itself changes some on Windows
            archive.writestr(info, "bad")
        link = ZipInfo("link.md")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "/etc/passwd")
    before = set(docs.parent.rglob("*"))
    result = ingest(file, content_dir)
    assert [entry.path for entry in result.files] == ["GOOD.md"]
    reasons = dict(result.skipped)
    assert reasons.pop("good.md") == "another file or folder has the same path"
    assert reasons.pop("link.md") == "a link"
    assert set(reasons.values()) == {"its path is not safe to use"}
    # On Windows, reading a zip turns "\\" into "/", which gives two of them the same path.
    assert len(reasons) >= len(unsafe) - 1
    new = set(docs.parent.rglob("*")) - before
    assert all(path == content_dir or path.is_relative_to(content_dir) for path in new)


def test_a_file_and_a_folder_of_the_same_path_in_a_zip(docs: Path, content_dir: Path) -> None:
    file = docs.parent / "repo.zip"
    with ZipFile(file, "w") as archive:
        for name in ("a.md", "a.md/in.md", "B.md/in.md", "b.md", "c/one.md", "c/two.md"):
            archive.writestr(name, "text")
    result = ingest(file, content_dir)
    assert [entry.path for entry in result.files] == ["B.md/in.md", "a.md", "c/one.md", "c/two.md"]
    reason = "another file or folder has the same path"
    assert result.skipped == [("a.md/in.md", reason), ("b.md", reason)]


def test_a_zip_that_unpacks_to_too_much_is_refused(
    docs: Path, content_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = docs.parent / "repo.zip"
    with ZipFile(file, "w", ZIP_DEFLATED) as archive:
        archive.writestr("a.md", "a" * 600)
        archive.writestr("b.md", "b" * 600)
        archive.writestr("video.mp4", "c" * 6000)  # is not read, so it does not count
    monkeypatch.setattr("interviewer.ingest.MAX_UNPACKED_BYTES", 1200)
    assert len(ingest(file, content_dir).files) == 2
    monkeypatch.setattr("interviewer.ingest.MAX_UNPACKED_BYTES", 1199)
    with pytest.raises(ContentError, match="the text and code in .*repo.zip is more than"):
        ingest(file, content_dir)


def test_damaged_zips(docs: Path, content_dir: Path) -> None:
    file = docs.parent / "repo.zip"
    file.write_text("not a zip")
    with pytest.raises(ContentError, match="is not a zip file that can be read"):
        ingest(file, content_dir)
    with ZipFile(file, "w") as archive:
        archive.writestr("a.md", "good")
        archive.writestr("b.md", "damaged")
        archive.writestr("c.md", "other", ZIP_BZIP2)
    file.write_bytes(file.read_bytes().replace(b"damaged", b"DAMAGED"))
    result = ingest(file, content_dir)
    assert [entry.path for entry in result.files] == ["a.md"]
    assert result.skipped[0][1].startswith("cannot be unpacked: Bad CRC-32")
    assert result.skipped[1] == ("c.md", "compressed in a way the app cannot read")
