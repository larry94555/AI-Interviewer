import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, ScriptedAnswer

from interviewer import cli
from interviewer.cli import main
from interviewer.ingest import ingest
from interviewer.model_config import ModelConfig

TOPICS = [("Start", 1), ("Saving", 1), ("Files", 2), ("Locks", 2), ("Errors", 1)]

Change = Callable[[dict[str, Any]], object]


class Planner(FakeModelClient):
    """Sums up each part and plans TOPICS, with one of the changes made to each plan in turn."""

    def __init__(self, *changes: Change | None, length: int = 0) -> None:
        super().__init__({})
        self.changes = iter(changes)
        self.asked: list[str] = []  # for a plan
        self.length = length  # of each summary, at least

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        self.prompts.append((role, prompt))
        if role == "chunk_summarizer":
            file = "a/one.md" if '"a/one.md"' in prompt else "b/two.md"
            point = {"text": f"Point of {file}", "file": file, "first_line": 1, "last_line": 2}
            return {"summary": f"About {file}.".ljust(self.length, "x"), "points": [point]}
        self.asked.append(prompt)
        plan = {"topics": [topic(title, level) for title, level in TOPICS], "left_out": []}
        change = next(self.changes, None)
        if change:
            change(plan)
        return plan


def topic(title: str, level: int) -> dict[str, Any]:
    return {"level": level, "title": title, "about": f"All of {title}.", "parts": [1, 2]}


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Two parts: a/one.md and b/two.md."""
    for name in ("a/one.md", "b/two.md"):
        file = tmp_path / "docs" / name
        file.parent.mkdir(parents=True)
        file.write_text(f"# {name}\n" + "word\n" * 2500, "utf-8")
    return ingest(tmp_path / "docs", tmp_path / "ai-interviewer-data" / "content").workspace


Run = Callable[[Planner], int]


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, workspace: Path) -> Run:
    def run(client: Planner) -> int:
        def fake(models: ModelConfig) -> Planner:
            return client

        monkeypatch.setattr(cli, "AgentSdkClient", fake)
        return main(["topics", "plan", str(workspace)])

    return run


def events(workspace: Path, name: str) -> list[dict[str, Any]]:
    log = workspace.parents[1] / "logs" / "interviewer.log"
    lines = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    return [line for line in lines if line["event"] == name]


def test_plans_the_topics_from_the_summaries(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    client = Planner()
    assert run(client) == 0
    assert (
        "Asking claude-sonnet-5-6 for the topics\n"
        "A Start: All of Start.\n"
        "B Saving: All of Saving.\n"
        "  B.1 Files: All of Files.\n"
        "  B.2 Locks: All of Locks.\n"
        "C Errors: All of Errors.\n"
        "Topics: 5, main topics: 3\n"
        "Parts of the content in no topic: 0\n"
    ) in capsys.readouterr().out
    (prompt,) = client.asked
    block = re.fullmatch(r"<(content-\w{16})>\n(.*)</\1>", prompt, re.S)
    assert block and block[2] == (
        "=== Part 1: a/one.md lines 1 to 2501 ===\nAbout a/one.md.\n\n"
        '- Point of a/one.md ("a/one.md", lines 1 to 2)\n\n'
        "=== Part 2: b/two.md lines 1 to 2501 ===\nAbout b/two.md.\n\n"
        '- Point of b/two.md ("b/two.md", lines 1 to 2)\n'
    )
    # All look things up in the same copy, which is gone afterwards.
    (copy,) = set(client.read_folders)
    assert copy and not copy.exists()
    (end,) = events(workspace, "topic.plan.end")
    assert (end["topics"], end["retries"], end["finished"]) == (5, 0, True)
    assert events(workspace, "topic.plan.start")[0]["parts"] == 2


def test_a_plan_is_made_again_only_when_something_changed(
    workspace: Path, tmp_path: Path, run: Run
) -> None:
    run(Planner())
    client = Planner()
    assert (run(client), client.prompts) == (0, [])

    (tmp_path / "docs" / "b" / "two.md").write_text("# New\n" + "word\n" * 2500, "utf-8")
    ingest(tmp_path / "docs", workspace.parent)
    client = Planner()
    assert (run(client), len(client.asked)) == (0, 1)

    (tmp_path / "models.toml").write_text("[models]\ntopic_modeler = 'claude-opus-5-6'\n", "utf-8")
    client = Planner()
    assert (run(client), len(client.prompts)) == (0, 1)


@pytest.mark.parametrize("damage", ["{", '{"topics": [], "left_out": []}'])
def test_a_damaged_plan_is_made_again(workspace: Path, run: Run, damage: str) -> None:
    run(Planner())
    (file,) = (workspace / "topic_answers").iterdir()
    file.write_text(damage, "utf-8")
    client = Planner()
    assert (run(client), len(client.prompts)) == (0, 1)


def omit(plan: dict[str, Any], *reasons: str) -> None:
    """Part 2 is then in no topic."""
    for planned in plan["topics"]:
        planned["parts"] = [1, 1]
    plan["left_out"] = [{"part": 2, "reason": reason} for reason in reasons]


def test_a_part_that_is_left_out_on_purpose_is_shown(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    client = Planner(lambda plan: omit(plan, "Only filler."))
    assert (run(client), len(client.asked)) == (0, 1)
    shown = "In no topic: Only filler.\n  b/two.md lines 1 to 2501\nTopics: 5, main topics: 3\n"
    assert shown + "Parts of the content in no topic: 1\n" in capsys.readouterr().out
    assert events(workspace, "topic.plan.end")[0]["left_out"] == 1
    assert run(Planner()) == 0  # the saved plan shows it too
    assert shown in capsys.readouterr().out


def first_topic(**fields: Any) -> Change:
    return lambda plan: plan["topics"][0].update(fields)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda plan: plan["topics"].pop(), "level 1: 2 topics, must be 3 to 8"),
        (lambda plan: plan["topics"].pop(2), "B 'Saving': 1 subtopics, must be 2 to 8"),
        (lambda plan: plan.update(topics=plan["topics"] * 9), "27 topics at level 1, must be at"),
        (lambda plan: plan["topics"][2].update(level=3), "'Files': level 3 cannot follow level 1"),
        (
            lambda plan: plan["topics"].extend(topic("Deep", level) for level in range(2, 6)),
            "'Deep': level 5 cannot follow level 4, and levels go from 1 to 4",
        ),
        (first_topic(level=0), "'Start': level 0 cannot follow level 0"),
        (first_topic(title=" "), "A ' ': title is empty"),
        (first_topic(about="\n"), "A 'Start': about is empty"),
        (first_topic(title="SAVING "), "B 'Saving': a topic beside it has the same title"),
        (
            lambda plan: plan["topics"][3].update(about="all of  files."),
            "B.2 'Locks': a topic beside it has the same about",
        ),
        (lambda plan: omit(plan), "part 2 is in no topic, and left_out gives no reason for it"),
        (lambda plan: omit(plan, " "), "part 2 is in no topic, and left_out gives no reason"),
        (first_topic(parts=[]), "A 'Start': parts must name some of 1 to 2"),
        (first_topic(parts=[3]), "A 'Start': parts must name some of 1 to 2"),
        (first_topic(parts="all"), "topics[0].parts: Input should be"),
    ],
)
def test_a_plan_that_breaks_a_rule_is_asked_for_again(
    workspace: Path, run: Run, change: Change, problem: str
) -> None:
    client = Planner(change)
    assert (run(client), len(client.asked)) == (0, 2)
    assert client.asked[1].startswith("That answer cannot be used:\n  ")
    assert problem in client.asked[1]
    assert len(events(workspace, "topic.plan.retry")) == 1
    assert events(workspace, "topic.plan.end")[0]["retries"] == 1


def test_the_limits_are_settings(tmp_path: Path, run: Run) -> None:
    assert run(Planner()) == 0
    settings = tmp_path / "interviewer.toml"
    settings.write_text("max_topics = 5\nmax_levels = 2\n", "utf-8")
    client = Planner(lambda plan: plan["topics"].append(topic("More", 1)))
    assert (run(client), len(client.asked)) == (0, 2)  # other limits, so another plan
    assert "6 topics, must be at most 5" in client.asked[1]
    assert "At most 2 levels, and at most 5 topics in all; 5 to 5 suit" in client.system_prompts[-1]
    settings.write_text("max_levels = 1\n", "utf-8")
    client = Planner(None, lambda plan: plan.update(topics=[topic(t, 1) for t in "abc"]))
    assert run(client) == 0
    assert "level 2 cannot follow level 1, and levels go from 1 to 1" in client.asked[1]


def test_gives_up_after_three_attempts(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    client = Planner(*[lambda plan: plan["topics"].pop()] * 3)
    assert (run(client), len(client.asked)) == (1, 3)
    error = capsys.readouterr().err
    assert "no usable topics in 3 attempts" in error and "2 topics, must be 3 to 8" in error
    (end,) = events(workspace, "topic.plan.end")
    assert (end["retries"], end["finished"]) == (2, False)
    client = Planner()  # the summaries were saved
    assert (run(client), len(client.prompts)) == (0, 1)


def test_large_material_goes_without_the_points_or_not_at_all(
    tmp_path: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = tmp_path / "interviewer.toml"
    settings.write_text("max_summary_chars = 10_000", "utf-8")
    client = Planner(length=6000)
    assert (run(client), client.asked) == (1, [])
    error = capsys.readouterr().err
    assert "too large for one topic tree (2 parts)" in error
    assert "raise max_summary_chars, now 10000, in interviewer.toml" in error
    settings.write_text("max_summary_chars = 12_150", "utf-8")
    client = Planner(length=6000)
    assert run(client) == 0
    assert "About b/two.md." in client.asked[0] and "Point of" not in client.asked[0]


def test_a_folder_that_cannot_be_written_is_an_error(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "topic_answers").touch()
    client = Planner()
    assert (run(client), client.asked) == (1, [])
    assert "cannot write in" in capsys.readouterr().err
