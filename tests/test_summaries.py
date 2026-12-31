import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, ScriptedAnswer

from interviewer import cli, locks, summaries
from interviewer.cli import main
from interviewer.config import load_config
from interviewer.ingest import ingest
from interviewer.model import UnusableAnswer
from interviewer.model_config import ModelConfig, load_model_config
from interviewer.summaries import CHUNK_CHARS, Chunk, split, summarize
from interviewer.usage import calls_today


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
    half = "x" * (CHUNK_CHARS // 2)  # and a little more, with its header
    files = [("a/1.md", half), ("a/2.md", "2"), ("b/3.md", "3"), ("c/4.md", "4")]
    assert [[span.file for span in chunk.spans] for chunk in split(files)] == [
        ["a/1.md", "a/2.md"],
        ["b/3.md", "c/4.md"],
    ]


@pytest.mark.parametrize(
    ("file", "start"), [("a.md", "## Next"), ("a.py", "def f():"), ("a.txt", "    indented")]
)
def test_a_long_file_is_cut_where_a_section_starts(file: str, start: str) -> None:
    lines = ["    word"] * 4000  # about 14 characters each with the number, so 2,931 fit
    lines[1999:2001] = ["", start]
    lines[2500:2502] = ["", "A paragraph" if file == "a.md" else "    word"]
    first, second = split([(file, "\n".join(lines))])
    ((_, one, cut),), ((_, after, end),) = spans(first), spans(second)
    assert (one, after, end) == (1, cut + 1, 4000)
    assert 2900 < cut < 2950 if file == "a.txt" else cut == 2000


def test_no_part_is_too_long_and_nothing_is_lost() -> None:
    text = "\n".join("y" * (n * 997 % 50_000) for n in range(30))
    chunks = split([("a.js", text)])
    assert all(len(chunk.text) <= CHUNK_CHARS for chunk in chunks)
    rows = [row for chunk in chunks for row in re.findall(r"^\d+\t(.*)$", chunk.text, re.M)]
    assert "".join(rows) == text.replace("\n", "")
    assert spans(chunks[-1])[-1][2] == 30


def test_headers_and_line_numbers_count_too() -> None:
    short_lines = split([("a.txt", "x\n" * 20_000)])
    tiny_files = split([(f"folder/{number}.txt", "x") for number in range(3000)])
    for chunks in (short_lines, tiny_files):
        assert all(CHUNK_CHARS // 2 < len(chunk.text) <= CHUNK_CHARS for chunk in chunks[:-1])
    assert sum(chunk.text.count("\tx\n") for chunk in short_lines) == 20_000
    assert sum(len(chunk.spans) for chunk in tiny_files) == 3000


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
        file.write_text(f"# {name}\n" + "word\n" * 2500, "utf-8")
    return ingest(tmp_path / "docs", tmp_path / "ai-interviewer-data" / "content").workspace


def run(
    monkeypatch: pytest.MonkeyPatch,
    workspace: Path,
    *answers: ScriptedAnswer,
    delay: float = 0,
    lookups: int = 0,
) -> tuple[int, FakeModelClient]:
    client = FakeModelClient({"chunk_summarizer": answers}, delay, lookups)

    def fake(models: ModelConfig) -> FakeModelClient:
        return client

    monkeypatch.setattr(cli, "AgentSdkClient", fake)
    return main(["topics", "summarize", str(workspace)]), client


def saved(workspace: Path) -> list[dict[str, Any]]:
    files = (workspace / "summaries").iterdir()
    found = [json.loads(file.read_text("utf-8")) for file in files]
    return sorted(found, key=lambda summary: str(summary["spans"]))


def test_saves_a_summary_of_each_part(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    one = answer("a/one.md", (1, 1), (2, 9), (2500, 2502), (3, 2), (0, 1))  # the last 3 are wrong
    code, client = run(monkeypatch, workspace, one, answer("b/two.md", (7, 7)))
    assert code == 0
    first, second = saved(workspace)
    assert first == {
        "summary": "About a/one.md.",
        "points": one["points"][:2],
        "spans": [{"file": "a/one.md", "first_line": 1, "last_line": 2501}],
        "content": None,
    }
    assert second["points"][0]["file"] == "b/two.md"
    output = capsys.readouterr().out
    assert "Parts: 2, already summarized: 0\nClaude calls that follow: 2, to claude-h" in output
    assert "Part 1 of 2: a/one.md lines 1 to 2501, points: 2\n" in output
    assert "Summaries: 2, points: 3\n" in output

    copies = client.read_folders
    assert copies[0] and copies == [copies[0]] * 2 and not copies[0].exists()
    # The content stands in a block that it cannot end itself.
    blocks = [
        re.fullmatch(r"<(content-\w{16})>\n(.*)</\1>", prompt, re.S) for _, prompt in client.prompts
    ]
    assert blocks[0] and blocks[1] and blocks[0][1] != blocks[1][1]
    assert blocks[0][2].startswith('=== "a/one.md", lines 1 to 2501 ===\n1\t# a/one.md\n')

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
    code, client = run(monkeypatch, workspace, answer("a/one.md", (1, 1)), *[bad] * 3)
    assert len(client.prompts) == 4  # the second part 3 times
    output = capsys.readouterr()
    assert code == 1
    assert "Claude gave no" in output.err and "of part 2" in output.err
    assert "What is done is saved" in output.out
    assert len(saved(workspace)) == 1
    code, client = run(monkeypatch, workspace, answer("b/two.md", (1, 1)))
    assert (code, len(client.prompts), len(saved(workspace))) == (0, 1, 2)


def test_a_summary_with_only_wrong_pointers_is_asked_for_again(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Claude once gave 33 points for a part, and none of them led to its lines."""
    wrong = answer("docs/b/two.md", *[(1, 1)] * 33)
    right = answer("b/two.md", (7, 7))
    given = (answer("a/one.md", (1, 1)), wrong, right)
    code, client = run(monkeypatch, workspace, *given, lookups=1)
    assert (code, len(client.prompts)) == (0, 3)
    again = client.prompts[2][1]
    assert "none of the 33 points" in again
    assert 'the first one: "docs/b/two.md", lines 1 to 1.' in again
    assert again.count('\n  "b/two.md", lines 1 to 2501\n') == 1
    assert saved(workspace)[1]["points"] == right["points"]
    log = workspace.parents[1] / "logs" / "interviewer.log"
    events = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    (retry,) = (event for event in events if event["event"] == "topic.chunk.retry")
    assert (retry["part"], retry["attempt"], retry["wrong_pointers"]) == (2, 1, 33)
    (end,) = (e for e in events if e["event"] == "topic.chunk.end" and e["part"] == 2)
    assert (end["retries"], end["lookups"], end["points"], end["finished"]) == (1, 2, 1, True)


def test_a_summary_that_claude_code_gave_up_on_is_asked_for_again(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gave_up = UnusableAnswer("Claude did not answer in the form that was asked for")
    wrong, right = answer("docs/b/two.md", (1, 1)), answer("b/two.md", (7, 7))
    given = (answer("a/one.md", (1, 1)), wrong, gave_up, right)
    code, client = run(monkeypatch, workspace, *given, lookups=1)
    assert (code, len(client.prompts)) == (0, 4)
    assert "not answer in the form that was asked for" in client.prompts[3][1]
    assert saved(workspace)[1]["points"] == right["points"]
    log = workspace.parents[1] / "logs" / "interviewer.log"
    events = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    retries = [event for event in events if event["event"] == "topic.chunk.retry"]
    assert [event["wrong_pointers"] for event in retries] == [1, 0]
    (end,) = (e for e in events if e["event"] == "topic.chunk.end" and e["part"] == 2)
    assert (end["retries"], end["lookups"], end["finished"]) == (2, 3, True)


def test_a_summary_that_used_other_files_is_made_again_when_any_changes(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    both = (answer("a/one.md", (1, 1)), answer("b/two.md", (1, 1)))
    run(monkeypatch, workspace, *both, lookups=1)
    assert run(monkeypatch, workspace)[1].prompts == []
    (tmp_path / "docs" / "b" / "two.md").write_text("# New\n" + "word\n" * 2500, "utf-8")
    ingest(tmp_path / "docs", workspace.parent)
    assert len(run(monkeypatch, workspace, *both)[1].prompts) == 2


def test_a_new_code_map_counts_as_a_change(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    both = (answer("a/one.md", (1, 1)), answer("b/two.md", (1, 1)))
    run(monkeypatch, workspace, *both, lookups=1)
    code_map = workspace / "source" / "code_map.md"
    for text in ("# Made by one version", "# Made by another"):
        code_map.write_text(text, "utf-8")
        assert len(run(monkeypatch, workspace, *both, lookups=1)[1].prompts) == 2
        assert run(monkeypatch, workspace)[1].prompts == []


@pytest.mark.parametrize(
    ("caps", "expected"),
    [
        ("", 3),
        ("[caps.run]\nall = 100", 3),
        ("[caps.run]\nall = 44", 2),
        ("[caps.day]\nclaude-haiku-5-5 = 29", 1),
        ("[caps.run]\nall = 2", 1),
        ("[caps.run]\nclaude-opus-5-6 = 0", 3),  # another model
    ],
)
def test_a_small_cap_lets_fewer_parts_run_side_by_side(
    tmp_path: Path, caps: str, expected: int
) -> None:
    (tmp_path / "models.toml").write_text(caps, "utf-8")
    models = load_model_config(tmp_path)
    assert summaries.side_by_side(models, "claude-haiku-5-5") == expected


def test_an_ingest_during_the_run_does_not_reach_the_lookups(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = []

    class Client(FakeModelClient):
        def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
            (tmp_path / "docs" / "a" / "one.md").write_text("Other version", "utf-8")
            (tmp_path / "docs" / "main.py").write_text("def new(): ...", "utf-8")
            ingest(tmp_path / "docs", workspace.parent)
            folder = self.read_folders[-1]
            assert folder
            seen.append(sorted(path.name for path in folder.rglob("*") if path.is_file()))
            assert (folder / "files" / "a" / "one.md").read_text("utf-8").startswith("# a/one.md")
            return super().next_answer(role, prompt)

    (tmp_path / "docs" / "main.py").write_text("def old(): ...", "utf-8")
    ingest(tmp_path / "docs", workspace.parent)
    answers = [answer("a/one.md", (1, 1)), answer("b/two.md", (1, 1))]
    client = Client({"chunk_summarizer": answers})
    asyncio.run(summarize(client, load_model_config(tmp_path), workspace))
    assert seen == [["code_map.md", "main.py", "one.md", "two.md"]] * 2


def test_lookups_count_for_the_caps(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    both = (answer("a/one.md", (1, 1)), answer("b/two.md", (1, 1)))
    (tmp_path / "models.toml").write_text("[caps.run]\nall = 7\n", "utf-8")
    assert run(monkeypatch, workspace, *both, lookups=3)[0] == 1  # needs 2 times 4
    assert calls_today(load_config().settings.calls_file).total() == 7
    assert len(saved(workspace)) == 1  # the other one had all its calls


@pytest.mark.parametrize("cap", [1, 2])
def test_at_a_cap_the_calls_that_were_made_are_saved(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, cap: int
) -> None:
    """More workers than calls allowed, and answers that take longer than reaching the cap."""
    monkeypatch.setattr(summaries, "side_by_side", lambda *_: 3)  # as when the day is almost used
    docs = Path(json.loads((workspace / "source" / "manifest.json").read_text("utf-8"))["source"])
    (docs / "c").mkdir()
    (docs / "c" / "three.md").write_text("word\n" * 2500, "utf-8")
    ingest(docs, workspace.parent)
    (docs.parent / "models.toml").write_text(f"[caps.run]\nall = {cap}\n", "utf-8")
    answers = [answer(name, (1, 1)) for name in ("a/one.md", "b/two.md", "c/three.md")]
    for made in range(cap, 3, cap):
        code, _ = run(monkeypatch, workspace, *answers[made - cap :], delay=0.2)
        assert (code, len(saved(workspace))) == (1, made)
    code, _ = run(monkeypatch, workspace, *answers[-1:], delay=0.2)
    assert (code, len(saved(workspace))) == (0, 3)


@pytest.mark.parametrize("damage", ["json", "summary", "point", "spans"])
def test_a_damaged_summary_is_made_again(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    both = (answer("a/one.md", (1, 1)), answer("b/two.md", (1, 1)))
    run(monkeypatch, workspace, *both)
    for file in (workspace / "summaries").iterdir():
        data = json.loads(file.read_text("utf-8"))
        if damage == "summary":
            data["summary"] = " "
        elif damage == "point":
            data["points"][0]["last_line"] = 9999
        elif damage == "spans":
            data["spans"][0]["last_line"] = 9999
        file.write_text("{" if damage == "json" else json.dumps(data), "utf-8")
    assert len(run(monkeypatch, workspace, *both)[1].prompts) == 2
    assert len(saved(workspace)) == 2


def test_a_folder_that_cannot_be_written_is_an_error(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "summaries").touch()
    code, client = run(monkeypatch, workspace)
    assert (code, client.prompts) == (1, [])
    assert "cannot write in" in capsys.readouterr().err


@pytest.mark.parametrize("damage", ["none", "version", "missing", "changed", "outside"])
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
    elif damage == "changed":
        (workspace / "source" / "files" / "a" / "one.md").write_text("Other", "utf-8")
    else:
        if damage == "version":
            data["version"] = 2
        else:
            data["files"][0]["path"] = "../manifest.json"
        manifest.write_text(json.dumps(data), "utf-8")
    code, client = run(monkeypatch, workspace)
    assert (code, client.prompts) == (1, [])
    assert "is not a complete workspace, or a file in it was changed" in capsys.readouterr().err


def test_an_ingest_cannot_replace_the_files_while_they_are_read(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(locks, "LOCK_SECONDS", 0.05)
    with locks.one_at_a_time(workspace.parent / "publishing.lock"):  # as an ingest does
        assert run(monkeypatch, workspace)[0] == 1
    assert "cannot lock" in capsys.readouterr().err
