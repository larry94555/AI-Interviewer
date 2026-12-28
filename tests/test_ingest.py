import hashlib
import json
import os
from pathlib import Path

import pytest

from interviewer.cli import main
from interviewer.ingest import ContentError, ingest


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
    copied = (result.workspace / "files" / "intro.md").read_bytes()
    assert copied == b"# Intro\n\nHello\n"
    manifest = json.loads((result.workspace / "manifest.json").read_text("utf-8"))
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
    assert not (workspace / "files" / "intro.md").exists()
    assert (workspace / "files" / "new.markdown").read_text() == "New"
    assert (workspace / "topics.json").exists()
    assert list(content_dir.iterdir()) == [workspace]  # nothing unfinished is left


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
    assert (workspace / "files" / "intro.md").read_bytes() == expected.encode()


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
    try:
        (docs / "file.md").symlink_to(outside / "secret.md")
        (docs / "folder").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Windows allows links only in developer mode")
    result = ingest(docs, content_dir)
    assert len(result.files) == 2
    assert result.skipped == [("folder", "a link"), ("file.md", "a link")]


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


def test_a_failed_refresh_keeps_the_earlier_workspace(
    docs: Path, content_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = ingest(docs, content_dir).workspace
    before = (workspace / "manifest.json").read_text("utf-8")

    def refuse(path: Path, target: Path) -> Path:
        raise PermissionError(13, "Permission denied", str(path), None, str(target))

    monkeypatch.setattr(Path, "rename", refuse)  # as Windows does while a file is open
    with pytest.raises(ContentError, match="cannot read or write .*Permission denied"):
        ingest(docs, content_dir)
    assert (workspace / "manifest.json").read_text("utf-8") == before
    assert (workspace / "files" / "intro.md").exists()


def test_nothing_to_read_keeps_the_earlier_workspace(docs: Path, content_dir: Path) -> None:
    workspace = ingest(docs, content_dir).workspace
    (docs / "intro.md").write_text("")
    (docs / "guide" / "Setup.TXT").unlink()
    with pytest.raises(ContentError, match=r"(?s)no text to read in .*intro\.md: empty"):
        ingest(docs, content_dir)
    assert (workspace / "files" / "intro.md").exists()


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
