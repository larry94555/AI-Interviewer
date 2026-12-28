import json
import re
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient

from interviewer import cli
from interviewer.cli import main
from interviewer.ingest import ingest
from interviewer.model_config import ModelConfig
from interviewer.summaries import CHUNK_CHARS, Chunk, split


def spans(chunk: Chunk) -> list[tuple[str, int, int]]:
    return [(span.file, span.first_line, span.last_line) for span in chunk.spans]


def test_small_files_share_a_part_with_their_line_numbers() -> None:
    (chunk,) = split([("a.md", "# A\n\ntext\n"), ("b/c.py", "x = 1")])
    assert spans(chunk) == [("a.md", 1, 3), ("b/c.py", 1, 1)]
    assert chunk.text == (
        '=== "a.md", lines 1 to 3 ===\n1\t# A\n2\t\n3\ttext\n'
        '=== "b/c.py", lines 1 to 1 ===\n1\tx = 1\n'
    )


def test_a_folder_starts_a_new_part_when_the_last_one_is_half_full() -> None:
    half = "x" * (CHUNK_CHARS // 2)
    files = [("a/1.md", half), ("a/2.md", "2"), ("b/3.md", "3"), ("c/4.md", "4")]
    assert [[span.file for span in chunk.spans] for chunk in split(files)] == [
        ["a/1.md", "a/2.md"],
        ["b/3.md", "c/4.md"],
    ]


@pytest.mark.parametrize(
    ("file", "start"), [("a.md", "## Next"), ("a.py", "def f():"), ("a.txt", "    indented")]
)
def test_a_long_file_is_cut_where_a_section_starts(file: str, start: str) -> None:
    lines = ["    word"] * 6000  # 9 characters each with the line end, so 4444 fit
    lines[2999:3001] = ["", start]
    lines[4000:4002] = ["", "A paragraph" if file == "a.md" else "    word"]
    first, second = split([(file, "\n".join(lines))])
    cut = 4444 if file == "a.txt" else 3000
    assert spans(first)[0][1] == 1 and spans(second)[0][2] == 6000
    assert spans(second)[0][1] == spans(first)[0][2] + 1
    assert abs(spans(first)[0][2] - cut) <= 2
    if file != "a.txt":
        assert f"\n3001\t{start}\n" in second.text


def test_no_part_is_too_long_and_nothing_is_lost() -> None:
    text = "\n".join("y" * (n * 997 % 50_000) for n in range(30))
    chunks = split([("a.js", text)])
    assert all(chunk.chars <= CHUNK_CHARS for chunk in chunks)
    rows = [row for chunk in chunks for row in re.findall(r"^\d+\t(.*)$", chunk.text, re.M)]
    assert "".join(rows) == text.replace("\n", "")
    assert spans(chunks[-1])[-1][2] == 30


def answer(file: str, *lines: tuple[int, int]) -> dict[str, Any]:
    points = [
        {"text": f"Point {first}.", "file": file, "first_line": first, "last_line": last}
        for first, last in lines
    ]
    return {"summary": f"About {file}.", "points": points}


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Two parts: a/one.md and b/two.md."""
    for name in ("a/one.md", "b/two.md"):
        file = tmp_path / "docs" / name
        file.parent.mkdir(parents=True)
        file.write_text(f"# {name}\n" + "word\n" * 5000, "utf-8")
    return ingest(tmp_path / "docs", tmp_path / "ai-interviewer-data" / "content").workspace


def run(
    monkeypatch: pytest.MonkeyPatch, workspace: Path, *answers: dict[str, Any]
) -> tuple[int, FakeModelClient]:
    client = FakeModelClient({"chunk_summarizer": answers})

    def fake(models: ModelConfig) -> FakeModelClient:
        return client

    monkeypatch.setattr(cli, "AgentSdkClient", fake)
    return main(["topics", "summarize", str(workspace)]), client


def saved(workspace: Path) -> list[dict[str, Any]]:
    files = (workspace / "summaries").iterdir()
    summaries = [json.loads(file.read_text("utf-8")) for file in files]
    return sorted(summaries, key=lambda summary: str(summary["spans"]))


def test_saves_a_summary_of_each_part(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    one = answer("a/one.md", (1, 1), (2, 9), (5000, 5002), (3, 2), (0, 1))  # the last 3 are wrong
    code, client = run(monkeypatch, workspace, one, answer("b/two.md", (7, 7)))
    assert code == 0
    first, second = saved(workspace)
    assert first == {
        "summary": "About a/one.md.",
        "points": one["points"][:2],
        "spans": [{"file": "a/one.md", "first_line": 1, "last_line": 5001}],
    }
    assert second["points"][0]["file"] == "b/two.md"
    output = capsys.readouterr().out
    assert "Parts: 2, already summarized: 0\nClaude calls that follow: 2, to claude-h" in output
    assert "Part 1 of 2: a/one.md lines 1 to 5001, points: 2\n" in output
    assert "Summaries: 2, points: 3\n" in output

    # The content stands in a block that it cannot end itself.
    blocks = [
        re.fullmatch(r"<(content-\w{16})>\n(.*)</\1>", prompt, re.S) for _, prompt in client.prompts
    ]
    assert blocks[0] and blocks[1] and blocks[0][1] != blocks[1][1]
    assert blocks[0][2].startswith('=== "a/one.md", lines 1 to 5001 ===\n1\t# a/one.md\n')

    log = workspace.parents[1] / "logs" / "interviewer.log"
    events = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    end = next(line for line in events if line["event"] == "topic.chunk.end")
    assert (end["part"], end["points"], end["wrong_pointers"], end["finished"]) == (1, 2, 3, True)
    assert sum(line["event"] == "topic.chunk.start" for line in events) == 2
    assert "About" not in log.read_text("utf-8")


def test_only_changed_parts_go_to_claude_again(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(monkeypatch, workspace, answer("a/one.md", (1, 1)), answer("b/two.md", (1, 1)))
    code, client = run(monkeypatch, workspace)
    assert (code, client.prompts) == (0, [])

    (tmp_path / "docs" / "b" / "two.md").write_text("# New\n", "utf-8")
    ingest(tmp_path / "docs", workspace.parent)
    code, client = run(monkeypatch, workspace, answer("b/two.md", (1, 1)))
    assert (code, len(client.prompts)) == (0, 1)
    assert "# New" in client.prompts[0][1]

    (tmp_path / "models.toml").write_text(
        "[models]\nchunk_summarizer = 'claude-sonnet-5-6'\n", "utf-8"
    )
    both = (answer("a/one.md", (1, 1)), answer("b/two.md", (1, 1)))
    assert len(run(monkeypatch, workspace, *both)[1].prompts) == 2


@pytest.mark.parametrize(
    "bad",
    [
        answer("a/one.md", (1, 1)),  # not in this part
        {**answer("b/two.md", (1, 1)), "summary": " "},
        {"summary": "No points"},
    ],
)
def test_a_run_that_stops_keeps_what_is_done(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bad: dict[str, Any],
) -> None:
    code, _ = run(monkeypatch, workspace, answer("a/one.md", (1, 1)), bad)
    output = capsys.readouterr()
    assert code == 1
    assert "Claude gave no" in output.err and "of part 2" in output.err
    assert "What is done is saved" in output.out
    assert len(saved(workspace)) == 1
    code, client = run(monkeypatch, workspace, answer("b/two.md", (1, 1)))
    assert (code, len(client.prompts), len(saved(workspace))) == (0, 1, 2)


def test_a_damaged_summary_is_made_again(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    both = (answer("a/one.md", (1, 1)), answer("b/two.md", (1, 1)))
    run(monkeypatch, workspace, *both)
    for file in (workspace / "summaries").iterdir():
        file.write_text("{", "utf-8")
    assert len(run(monkeypatch, workspace, *both)[1].prompts) == 2
    assert len(saved(workspace)) == 2


def test_a_folder_that_cannot_be_written_is_an_error(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "summaries").touch()
    code, client = run(monkeypatch, workspace)
    assert (code, client.prompts) == (1, [])
    assert "cannot write in" in capsys.readouterr().err


@pytest.mark.parametrize("damage", ["none", "version", "missing", "outside"])
def test_a_folder_that_is_no_workspace_is_refused(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    damage: str,
) -> None:
    manifest = workspace / "source" / "manifest.json"
    data = json.loads(manifest.read_text("utf-8"))
    if damage == "none":
        manifest.unlink()
    elif damage == "missing":
        (workspace / "source" / "files" / "a" / "one.md").unlink()
    else:
        if damage == "version":
            data["version"] = 2
        else:
            data["files"][0]["path"] = "../manifest.json"
        manifest.write_text(json.dumps(data), "utf-8")
    code, client = run(monkeypatch, workspace)
    assert (code, client.prompts) == (1, [])
    assert "is not a complete workspace. Run `interviewer ingest`" in capsys.readouterr().err
