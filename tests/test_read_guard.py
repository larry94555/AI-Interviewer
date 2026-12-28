import asyncio
from pathlib import Path
from typing import Any

import pytest

from interviewer.read_guard import ReadGuard


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    folder = tmp_path.resolve() / "source"
    (folder / "files").mkdir(parents=True)
    return folder


def test_paths_inside_become_full_paths(folder: Path) -> None:
    guard = ReadGuard(folder)
    inside = str(folder / "files" / "a.py")
    assert guard.check("Read", {"file_path": "files/a.py", "limit": 5}) == {
        "file_path": inside,
        "limit": 5,
    }
    assert guard.check("Read", {"file_path": inside}) == {"file_path": inside}
    # Without a path these two search the current folder, so that is filled in.
    assert guard.check("Grep", {"pattern": r"\.\./x"}) == {
        "pattern": r"\.\./x",
        "path": str(folder),
    }
    glob = {"pattern": "**/*.{py,ts}", "path": "files"}
    assert guard.check("Glob", glob) == {**glob, "path": str(folder / "files")}


@pytest.mark.parametrize(
    ("tool", "given"),
    [
        ("Read", {"file_path": "../secret.txt"}),
        ("Read", {"file_path": "files/../../secret.txt"}),
        ("Read", {"file_path": "/etc/passwd"}),
        ("Read", {"file_path": "../source-other/a.py"}),
        ("Read", {"file_path": "a\0b"}),
        ("Read", {"file_path": 5}),
        ("Grep", {"pattern": "x", "path": ".."}),
        ("Glob", {"pattern": "*", "path": "/"}),
        ("Glob", {"pattern": "../*"}),
        ("Glob", {"pattern": "/etc/*"}),
        ("Glob", {"pattern": "{x,/etc}/*"}),
        ("Glob", {"pattern": "~/*"}),
        ("Glob", {"pattern": r"C:\Users\*"}),
        ("Glob", {"pattern": r"\\server\share\*"}),
        ("Write", {"file_path": "files/a.py", "content": ""}),
        ("Bash", {"command": "ls"}),
        ("WebFetch", {"url": "https://example.com"}),
    ],
)
def test_everything_else_is_refused(folder: Path, tool: str, given: dict[str, Any]) -> None:
    assert ReadGuard(folder).check(tool, given) is None


def test_the_home_folder_is_never_meant(folder: Path) -> None:
    """The path that is used is one inside the folder, even if Claude Code would expand "~"."""
    assert ReadGuard(folder).check("Read", {"file_path": "~/a"}) == {
        "file_path": str(folder / "~" / "a")
    }


def test_a_link_that_leads_out_is_refused(folder: Path, tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("SECRET", "utf-8")
    try:
        (folder / "link.txt").symlink_to(tmp_path / "secret.txt")
    except OSError:
        pytest.skip("Windows allows links only in developer mode")
    assert ReadGuard(folder).check("Read", {"file_path": "link.txt"}) is None


def test_answers_in_the_form_claude_code_expects(folder: Path) -> None:
    def decide(tool: str, given: dict[str, Any]) -> Any:
        call: Any = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given}
        answer: Any = asyncio.run(ReadGuard(folder)(call, "id", {"signal": None}))
        return answer.get("hookSpecificOutput")

    assert decide("Read", {"file_path": "a"}) == {
        "hookEventName": "PreToolUse",
        "permissionDecision": "allow",
        "updatedInput": {"file_path": str(folder / "a")},
    }
    assert decide("Bash", {"command": "ls"})["permissionDecision"] == "deny"
    assert decide("StructuredOutput", {"summary": "x"}) is None  # no opinion: it is the answer
