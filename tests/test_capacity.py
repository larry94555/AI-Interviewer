import asyncio
import json
import subprocess
from collections import Counter
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, FakeModelSession, ScriptedAnswer

from interviewer import capacity, cli
from interviewer.capacity import capacity_spike, read_repo
from interviewer.cli import main
from interviewer.ingest import ContentError
from interviewer.model import ModelError, Reply
from interviewer.model_config import load_model_config

TREE: ScriptedAnswer = {"topics": [{"title": "Maps", "subtopics": []}, {"title": "Sets"}]}
CLAIMS: list[ScriptedAnswer] = [
    {"claims": [{"claim": f"{topic} claim {n}."} for n in range(35)]} for topic in ("Map", "Set")
]
GRADE: ScriptedAnswer = {"grade": "Met", "quote": "x", "reason": "y"}
SCRIPT: dict[str, list[ScriptedAnswer]] = {
    "chunk_summarizer": [["A summary."]] * 25,
    "topic_modeler": [TREE, *CLAIMS],
    "interviewer": [[f"Question {n}?"] for n in range(35)],
    "grader": [GRADE] * 105,
}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Tracks a text file, a binary one, an empty one and a deleted one, and ignores a secret."""
    folder = tmp_path / "repo"
    folder.mkdir()
    (folder / "a.py").write_text("x = 1\ny = 'é'\n", "utf-8")
    (folder / "b.bin").write_bytes(b"\xff\x00\x01")
    (folder / "zeros.txt").write_bytes(b"a\x00b")
    (folder / "empty.txt").touch()
    (folder / "gone.txt").write_text("gone", "utf-8")
    (folder / ".gitignore").write_text(".env\n", "utf-8")
    (folder / ".env").write_text("SECRET", "utf-8")
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    subprocess.run(["git", "-C", str(folder), "add", "."], check=True)
    (folder / "gone.txt").unlink()
    return folder


def measure(client: FakeModelClient, repo: Path) -> None:
    asyncio.run(capacity_spike(client, load_model_config(repo), repo))


def prompts(client: FakeModelClient, role: str) -> list[str]:
    return [prompt for sent_role, prompt in client.prompts if sent_role == role]


def test_reads_only_tracked_text_files(repo: Path) -> None:
    text = read_repo(repo)
    assert text == "=== .gitignore ===\n.env\n\n=== a.py ===\nx = 1\ny = 'é'\n\n"


def test_a_link_is_not_followed(repo: Path, tmp_path: Path) -> None:
    (tmp_path / "outside.txt").write_text("OUTSIDE", "utf-8")
    try:
        (repo / "link.txt").symlink_to(tmp_path / "outside.txt")
    except OSError:
        pytest.skip("this Windows account may not make links")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    assert "OUTSIDE" not in read_repo(repo)


def test_a_linked_folder_is_not_followed(repo: Path, tmp_path: Path) -> None:
    """Not to a folder outside, and not to an ignored one inside."""
    for name in ("outside", "inside"):
        (repo / name).mkdir()
        (repo / name / "file.txt").write_text("TRACKED", "utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    for name, target in (("outside", tmp_path / "other"), ("inside", repo / "ignored")):
        target.mkdir()
        (target / "file.txt").write_text("PRIVATE", "utf-8")
        (repo / name / "file.txt").unlink()
        (repo / name).rmdir()
        try:
            (repo / name).symlink_to(target, target_is_directory=True)
        except OSError:
            pytest.skip("this Windows account may not make links")
    text = read_repo(repo)
    assert "a.py" in text and "PRIVATE" not in text


def test_a_repository_reached_through_a_link_can_be_read(repo: Path, tmp_path: Path) -> None:
    try:
        (tmp_path / "link").symlink_to(repo, target_is_directory=True)
    except OSError:
        pytest.skip("this Windows account may not make links")
    assert read_repo(tmp_path / "link") == read_repo(repo)


def test_unusable_folder_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ContentError, match="is it a git repository"):
        read_repo(tmp_path / "missing")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    with pytest.raises(ContentError, match="no text files"):
        read_repo(tmp_path)
    monkeypatch.setattr(subprocess, "run", _no_git)
    with pytest.raises(ContentError, match="git is not installed"):
        read_repo(tmp_path)


def _no_git(*args: Any, **kwargs: Any) -> None:
    raise FileNotFoundError("git")


def test_makes_the_calls_of_a_build_an_interview_and_its_grading(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    client = FakeModelClient(SCRIPT)
    measure(client, repo)
    assert Counter(role for role, _ in client.prompts) == {
        "chunk_summarizer": 1,
        "topic_modeler": 3,
        "interviewer": 35,
        "grader": 105,
    }
    first, *later = prompts(client, "topic_modeler")[1:]
    assert "A summary." in first and "Maps" in first
    assert "A summary." not in later[0] and "Sets" in later[0]
    turns = prompts(client, "interviewer")
    # The 35 questions are spread over all 70 claims, and each answer goes into the next turn.
    assert "test next: Map claim 0." in turns[0] and "test next: Set claim 33." in turns[34]
    assert "as I remember: Map claim 0. Map claim 1. Map claim 2." in turns[1]
    grades = Counter(prompts(client, "grader"))
    assert len(grades) == 35 and set(grades.values()) == {3}
    assert any("Question 34?" in prompt and "Set claim 33." in prompt for prompt in grades)
    output = capsys.readouterr().out
    assert "| Final grading | claude-sonnet-5-6 | 105 | 0.0 |" in output
    assert "| Total |  | 144 | 0.0 |" in output
    assert "Topic build: 0.0 minutes" in output and "Finished: " in output


def test_large_repository_is_cut_to_the_first_parts(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(capacity, "CHUNK_CHARS", 10)
    monkeypatch.setattr(capacity, "MAX_CHUNKS", 2)
    client = FakeModelClient(SCRIPT)
    measure(client, repo)
    assert len(prompts(client, "chunk_summarizer")) == 2
    assert "a.py" not in "".join(prompts(client, "interviewer"))
    assert "only the first 2 of " in capsys.readouterr().out


def test_adds_up_the_tokens(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    send = FakeModelSession.send

    async def send_with_usage(self: FakeModelSession, prompt: str) -> AsyncIterator[str | Reply]:
        async for item in send(self, prompt):
            if isinstance(item, Reply):
                item.usage.update(input_tokens=2, output_tokens=100, cache_read_input_tokens=1)
            yield item

    monkeypatch.setattr(FakeModelSession, "send", send_with_usage)
    measure(FakeModelClient(SCRIPT), repo)
    output = capsys.readouterr().out
    assert "| Interview | claude-haiku-5-5 | 35 | 0.0 | 70 | 0 | 35 | 3,500 |" in output
    assert "| Total |  | 144 | 0.0 | 288 | 0 | 144 | 14,400 |" in output


@pytest.mark.parametrize(
    ("role", "answer", "message"),
    [
        ("chunk_summarizer", [" "], "an empty answer"),
        ("topic_modeler", {"topics": []}, "gave no topics"),
        ("interviewer", [], "an empty answer"),
    ],
)
def test_unusable_answer_is_an_error(
    repo: Path, role: str, answer: ScriptedAnswer, message: str
) -> None:
    with pytest.raises(ModelError, match=message):
        measure(FakeModelClient({**SCRIPT, role: [answer]}), repo)


def test_answer_without_an_end_is_an_error(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def send(self: FakeModelSession, prompt: str) -> AsyncIterator[str | Reply]:
        yield "half"

    monkeypatch.setattr(FakeModelSession, "send", send)
    with pytest.raises(ModelError, match="no complete answer"):
        measure(FakeModelClient(SCRIPT), repo)


def test_interrupted_answer_is_an_error(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def send(self: FakeModelSession, prompt: str) -> AsyncIterator[str | Reply]:
        yield Reply("half", interrupted=True)

    monkeypatch.setattr(FakeModelSession, "send", send)
    with pytest.raises(ModelError, match="no complete answer"):
        measure(FakeModelClient(SCRIPT), repo)
    assert "| Summaries | claude-haiku-5-5 | 0 |" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("role", "row"),
    [
        ("chunk_summarizer", "| Summaries | claude-haiku-5-5 | 0 |"),
        ("grader", "| Final grading | claude-sonnet-5-6 | 0 |"),
    ],
)
def test_a_failure_stops_the_calls_beside_it_before_the_report(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    role: str,
    row: str,
) -> None:
    """The second call fails while the others wait for Claude; they take a while to close."""
    monkeypatch.setattr(capacity, "CHUNK_CHARS", 10)
    started: list[str] = []
    stopped: list[int] = []
    send = FakeModelSession.send

    async def slow_send(self: FakeModelSession, prompt: str) -> AsyncIterator[str | Reply]:
        if self._role == role:
            started.append(prompt)
            number = len(started)
            if number == 2:
                await asyncio.sleep(0.01)
                raise ModelError("plan limit")
            try:
                await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                await asyncio.sleep(0.01)
                stopped.append(number)
                raise
        async for item in send(self, prompt):
            yield item

    async def run() -> str:
        with pytest.raises(ModelError, match="plan limit"):
            await capacity_spike(FakeModelClient(SCRIPT), load_model_config(repo), repo)
        assert sorted(stopped) == [1, 3]  # already here, not only once the loop closes
        report = capsys.readouterr().out
        await asyncio.sleep(0.1)
        return report

    monkeypatch.setattr(FakeModelSession, "send", slow_send)
    report = asyncio.run(run())
    assert len(started) == 3
    assert row in report and "NOT FINISHED" in report


def test_command_reports_what_was_used_until_a_cap(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "models.toml").write_text("[caps.run]\nall = 50\n", "utf-8")
    fake = FakeModelClient(SCRIPT)
    monkeypatch.setattr(cli, "AgentSdkClient", lambda models: fake)
    assert main(["spike", "capacity", str(repo)]) == 1
    output = capsys.readouterr()
    assert len(fake.prompts) == 50
    assert "| Final grading | claude-sonnet-5-6 | 11 |" in output.out
    assert "NOT FINISHED: stopped during Final grading." in output.out
    assert "The table holds completed calls only." in output.out
    assert "Finished: " not in output.out
    assert "the cap of 50 per run" in output.err
    log = tmp_path / "ai-interviewer-data" / "logs" / "interviewer.log"
    lines = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    ends = [line for line in lines if line["event"] == "capacity.phase.end"]
    assert [(end["phase"], end["completed_calls"], end["finished"]) for end in ends] == [
        ("Summaries", 1, True),
        ("Topic tree", 3, True),
        ("Interview", 35, True),
        ("Final grading", 11, False),
    ]
    assert len([line for line in lines if line["event"] == "capacity.phase.start"]) == 4
    assert "claim 0" not in log.read_text("utf-8")


def test_command_refuses_a_folder_without_git(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["spike", "capacity", str(tmp_path / "missing")]) == 1
    assert "is it a git repository" in capsys.readouterr().err
