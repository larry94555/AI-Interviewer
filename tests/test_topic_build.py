import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, ScriptedAnswer

from interviewer import cli, topic_build
from interviewer.cli import main
from interviewer.ingest import ingest
from interviewer.model_config import ModelConfig
from interviewer.tree import LineSource, load_tree, shape_problems

OUTLINE = [("Start", 1), ("Saving", 1), ("Files", 2), ("Locks", 2), ("Errors", 1)]
IDS = ["A", "B", "B.1", "B.2", "C"]

Change = Callable[[dict[str, Any]], object]


class Modeler(FakeModelClient):
    """Sums up, plans OUTLINE and writes 5 claims for each topic that it is asked about.

    ``changes`` are made to its answers as a topic modeler, one after the other.
    """

    def __init__(self, *changes: Change | None, delay: float = 0) -> None:
        super().__init__({}, delay)
        self.changes = iter(changes)
        self.asked: list[str] = []  # as a topic modeler
        self.last = ""

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        self.prompts.append((role, prompt))
        if role == "chunk_summarizer":
            file = "a/one.md" if '"a/one.md"' in prompt else "b/two.md"
            point = {"text": f"Point of {file}", "file": file, "first_line": 1, "last_line": 2}
            return {"summary": f"About {file}.", "points": [point]}
        self.asked.append(prompt)
        if not prompt.startswith("That answer cannot be used:"):
            self.last = prompt
        answer = claims(self.last) if "\n\nWrite the claims" in self.last else outline()
        change = next(self.changes, None)
        if change:
            change(answer)
        return answer


def outline() -> dict[str, Any]:
    """Only part 1 is in a topic."""
    topics = [
        {"level": level, "title": title, "about": f"All of {title}", "parts": [1]}
        for title, level in OUTLINE
    ]
    return {"topics": topics, "left_out": [{"part": 2, "reason": "Only filler."}]}


def claims(prompt: str) -> dict[str, Any]:
    ids = prompt.rpartition("Write the claims of these topics: ")[2].split(", ")
    return {
        "topics": [{"topic": id_, "claims": [claim(n, id_) for n in range(1, 6)]} for id_ in ids]
    }


def claim(line: int, id_: str = "A") -> dict[str, Any]:
    return {
        "text": f"Claim {line} of {id_}",
        "file": "a/one.md",
        "first_line": line,
        "last_line": line,
        "difficulty": "easy",
    }


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Two parts: a/one.md and b/two.md. Line 6 of the first is empty."""
    for name in ("a/one.md", "b/two.md"):
        file = tmp_path / "docs" / name
        file.parent.mkdir(parents=True)
        file.write_text(f"# {name}\n" + "word\n" * 4 + "\n" + "word\n" * 2500, "utf-8")
    return ingest(tmp_path / "docs", tmp_path / "ai-interviewer-data" / "content").workspace


Run = Callable[[Modeler], int]


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, workspace: Path) -> Run:
    def run(client: Modeler) -> int:
        def fake(models: ModelConfig) -> Modeler:
            return client

        monkeypatch.setattr(cli, "AgentSdkClient", fake)
        return main(["topics", "build", str(workspace)])

    return run


@pytest.fixture
def in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """One main topic after the other, so that a test knows which answer it changes."""
    monkeypatch.setattr(topic_build, "side_by_side", lambda *_: 1)


def events(workspace: Path, name: str) -> list[dict[str, Any]]:
    log = workspace.parents[1] / "logs" / "interviewer.log"
    lines = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    return [line for line in lines if line["event"] == name]


def test_builds_a_tree_that_keeps_the_rules(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    client = Modeler()
    assert run(client) == 0
    file = workspace / "topics.json"
    tree = load_tree(file)
    assert shape_problems(tree) == []
    assert [(topic.id, topic.title, level) for level, topic in tree.walk()] == [
        (id_, title, level) for id_, (title, level) in zip(IDS, OUTLINE, strict=True)
    ]
    assert tree.left_out == (LineSource(file="b/two.md", first_line=1, last_line=2506),)
    first = json.loads(file.read_text("utf-8"))["topics"][0]["claims"][0]
    assert first == {
        "id": "A-c1",
        "text": "Claim 1 of A",
        "source": {"file": "a/one.md", "first_line": 1, "last_line": 1},
        "difficulty": "easy",
    }
    output = capsys.readouterr().out
    assert "Main topics: 3, claims already written: 0\nClaude calls that follow: 3, to" in output
    assert "Topic B Saving: claims: 15\n" in output
    assert (
        "In no topic: Only filler.\n  b/two.md lines 1 to 2506\n"
        "Parts of the content in no topic: 1\n"
        f"Topics: 5, levels: 2, claims: 25\nLevel shares: 80 / 20\nTopic tree: {file}\n"
    ) in output

    assert all(
        'no claim is about these lines:\n- "b/two.md", lines 1 to 2506\n' in ask
        for ask in client.asked[1:]
    )
    # A main topic sees the whole plan, but only the parts that it draws on.
    _, *branches = client.asked
    assert len(branches) == 3
    for ask in branches:
        assert re.match(r"<(content-\w{16})>\nThe plan:\nA Start: All of Start\n.*</\1>", ask, re.S)
        assert "About a/one.md." in ask and "About b/two.md." not in ask
    # All look things up in the same copy, which is gone afterwards.
    (copy,) = set(client.read_folders)
    assert copy and not copy.exists()

    (start,), (end,) = events(workspace, "topic.build.start"), events(workspace, "topic.build.end")
    assert start["parts"] == 2
    assert (end["topics"], end["claims"], end["retries"], end["finished"]) == (5, 25, 0, True)


@pytest.mark.parametrize(
    ("levels", "shares"),
    [
        ([1, 1, 1], [100]),
        ([1, 2, 2, 1, 1], [80, 20]),
        ([1, 2, 3, 3, 2, 1, 1], [62, 31, 7]),
        ([1, 2, 3, 4, 4, 3, 2, 1, 1], [56, 28, 13, 3]),
    ],
)
def test_the_tree_proposes_the_default_share_of_each_level(
    workspace: Path,
    run: Run,
    capsys: pytest.CaptureFixture[str],
    levels: list[int],
    shares: list[int],
) -> None:
    def plan(answer: dict[str, Any]) -> None:
        answer["topics"] = [
            {"level": level, "title": f"T{n}", "about": f"All of T{n}", "parts": [1]}
            for n, level in enumerate(levels)
        ]

    assert run(Modeler(plan)) == 0
    file = workspace / "topics.json"
    assert json.loads(file.read_text("utf-8"))["level_shares"] == shares
    shown = f"Level shares: {' / '.join(map(str, shares))}"
    assert f"{shown}\n" in capsys.readouterr().out
    assert main(["tree", "weights", str(file)]) == 0
    output = capsys.readouterr().out
    assert output.startswith(f"{shown}  (default)\n")
    assert output.endswith("100.0000  Total\n")


def test_changed_shares_are_kept_and_shown(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    run(Modeler())
    file = workspace / "topics.json"
    tree = {**json.loads(file.read_text("utf-8")), "level_shares": [75, 25]}
    file.write_text(json.dumps(tree), "utf-8")
    capsys.readouterr()
    assert run(Modeler()) == 0
    assert "Level shares: 75 / 25\n" in capsys.readouterr().out
    assert main(["tree", "weights", str(file)]) == 0
    assert capsys.readouterr().out.startswith(f"Level shares: 75 / 25  ({file})\n")


def read_in(workspace: Path, text: str) -> None:
    """Change b/two.md, and ingest it."""
    docs = workspace.parents[2] / "docs"
    (docs / "b" / "two.md").write_text(text, "utf-8")
    ingest(docs, workspace.parent)


def test_a_tree_that_is_there_is_never_replaced(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    file = workspace / "topics.json"
    old = (workspace / "source" / "files" / "b" / "two.md").read_text("utf-8")
    run(Modeler())
    edited = file.read_text("utf-8").replace("Claim 1", "My claim")
    file.write_text(edited, "utf-8")
    read_in(workspace, old)  # unchanged
    client = Modeler()
    assert (run(client), client.prompts) == (0, [])
    assert "There is a topic tree of this content already" in capsys.readouterr().out

    read_in(workspace, "# New\n" + "word\n" * 2505)
    assert (run(client), client.prompts) == (1, [])
    assert "was not made from the content as it is now" in capsys.readouterr().err
    assert file.read_text("utf-8") == edited
    assert len(events(workspace, "tree.stale")) == 1

    file.unlink()
    assert (run(client), len(client.asked)) == (0, 4)


def test_a_tree_that_does_not_name_its_content_is_not_trusted(workspace: Path, run: Run) -> None:
    run(Modeler())
    file = workspace / "topics.json"
    tree = json.loads(file.read_text("utf-8"))
    del tree["content_hash"]
    file.write_text(json.dumps(tree), "utf-8")
    assert run(Modeler()) == 1


def test_nothing_is_saved_when_the_content_changes_during_the_build(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    client = Modeler(None, lambda _: read_in(workspace, "# New\n" + "word\n" * 2505))
    assert run(client) == 1
    assert "replaced the content during the build" in capsys.readouterr().err
    assert not (workspace / "topics.json").exists()
    assert events(workspace, "topic.build.end")[0]["finished"] is False


def test_a_tree_that_appears_during_the_build_is_not_replaced(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    file = workspace / "topics.json"
    assert run(Modeler(lambda _: file.write_text("mine", "utf-8"))) == 1
    assert "It is kept" in capsys.readouterr().err
    assert file.read_text("utf-8") == "mine"
    file.unlink()
    client = Modeler()  # what Claude wrote was saved
    assert (run(client), client.prompts) == (0, [])


@pytest.mark.parametrize("damaged", ["files/a/one.md", "manifest.json"])
@pytest.mark.parametrize("text", ["{", None])
def test_a_tree_of_files_that_were_changed_is_not_trusted(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str], damaged: str, text: str | None
) -> None:
    run(Modeler())
    before = (workspace / "topics.json").read_bytes()
    damage(workspace / "source" / damaged, text)
    client = Modeler()
    assert (run(client), client.prompts) == (1, [])
    assert "or a file in it was changed" in capsys.readouterr().err
    assert (workspace / "topics.json").read_bytes() == before


@pytest.mark.parametrize("text", ["{", None])
def test_nothing_is_saved_when_a_file_is_changed_during_the_build(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str], text: str | None
) -> None:
    file = workspace / "source" / "files" / "a" / "one.md"
    assert run(Modeler(lambda _: damage(file, text))) == 1
    assert "or a file in it was changed" in capsys.readouterr().err
    assert not (workspace / "topics.json").exists()


def damage(file: Path, text: str | None) -> None:
    if text is None:
        file.unlink()
    else:
        file.write_text(text, "utf-8")


def first_claim(**fields: Any) -> Change:
    return lambda answer: answer["topics"][0]["claims"][0].update(fields)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda a: a["topics"][0]["claims"].pop(), "A 'Start': 4 usable claims, must be 5 to 15"),
        (
            lambda a: a["topics"][0]["claims"].extend(claim(1, f"no {n}") for n in range(11)),
            "16 usable claims",
        ),
        (first_claim(text=" "), "do not exist: 1)"),
        (first_claim(text="claim 2  of a"), "4 usable claims"),  # the same as the next one
        (first_claim(file="none.md"), "do not exist: 1)"),
        (first_claim(file="b/two.md"), "left out of the interview or do not exist: 1)"),
        (first_claim(first_line=0), "do not exist: 1)"),
        (first_claim(first_line=2), "do not exist: 1)"),
        (first_claim(last_line=2507), "do not exist: 1)"),
        (first_claim(first_line=6, last_line=6), "do not exist: 1)"),
        (lambda a: a["topics"][0].update(topic="Z"), "it must have each of these topics once: A"),
        (first_claim(difficulty="?"), ".difficulty: Input"),
    ],
)
@pytest.mark.usefixtures("in_order")
def test_claims_that_break_a_rule_are_asked_for_again(
    workspace: Path, run: Run, change: Change, problem: str
) -> None:
    client = Modeler(None, change)
    assert (run(client), len(client.asked)) == (0, 5)
    assert client.asked[2].startswith("That answer cannot be used:\n  ")
    assert problem in client.asked[2]
    assert shape_problems(load_tree(workspace / "topics.json")) == []
    assert len(events(workspace, "topic.build.retry")) == 1
    assert events(workspace, "topic.build.end")[0]["retries"] == 1


@pytest.mark.usefixtures("in_order")
def test_unusable_claims_are_left_out_when_enough_remain(workspace: Path, run: Run) -> None:
    def add(answer: dict[str, Any]) -> None:
        answer["topics"][0]["claims"][:0] = [claim(9999, "no"), claim(1)]

    client = Modeler(None, add)
    assert (run(client), len(client.asked)) == (0, 4)
    pool = load_tree(workspace / "topics.json").topics[0].claims
    assert [(claim.id, claim.text) for claim in pool] == [
        (f"A-c{number}", f"Claim {number} of A") for number in range(1, 6)
    ]
    assert events(workspace, "topic.build.end")[0]["unusable_claims"] == 2


def repeat_a(*numbers: int) -> Change:
    """The answer for main topic C also has these claims of A, instead of its own."""

    def change(answer: dict[str, Any]) -> None:
        for number in numbers:
            answer["topics"][0]["claims"][number - 1]["text"] = f"claim {number}  of A"

    return change


@pytest.mark.usefixtures("in_order")
def test_main_topics_do_not_have_the_same_claim(workspace: Path, run: Run) -> None:
    client = Modeler(None, None, None, repeat_a(1), repeat_a(2))
    assert (run(client), len(client.asked)) == (0, 6)
    again, corrected = client.asked[4:]
    assert "so do not write them again:\n- Claim 1 of A\n" in again
    assert "C 'Errors': 4 usable claims" in corrected
    file = workspace / "topics.json"
    texts = [c.text.casefold() for _, topic in load_tree(file).walk() for c in topic.claims]
    assert len(set(texts)) == len(texts) == 25
    file.unlink()
    client = Modeler()  # both answers for C were saved
    assert (run(client), client.prompts) == (0, [])


@pytest.mark.usefixtures("in_order")
def test_a_repeated_claim_is_left_out_when_enough_remain(workspace: Path, run: Run) -> None:
    def add(answer: dict[str, Any]) -> None:
        answer["topics"][0]["claims"].append(claim(1))

    client = Modeler(None, None, None, add)
    assert (run(client), len(client.asked)) == (0, 4)
    assert len(load_tree(workspace / "topics.json").topics[2].claims) == 5


@pytest.mark.usefixtures("in_order")
def test_gives_up_after_three_attempts_and_keeps_the_rest(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    def bad(answer: dict[str, Any]) -> None:
        answer["topics"][0].update(claims=[])

    client = Modeler(None, None, bad, bad, bad)  # the plan and topic A are good
    assert (run(client), len(client.asked)) == (1, 5)
    output, error = capsys.readouterr()
    assert "no usable claims for topic B in 3 attempts" in error
    assert "B 'Saving': 0 usable" in error
    assert "Not finished. What is done is saved" in output
    assert not (workspace / "topics.json").exists()
    assert events(workspace, "topic.build.end")[0]["finished"] is False
    client = Modeler()
    assert (run(client), len(client.asked)) == (0, 2)  # topics B and C


def test_at_a_cap_the_calls_that_were_made_are_saved(
    tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three topics at once with calls left for two, whose answers take longer than the cap."""
    monkeypatch.setattr(topic_build, "side_by_side", lambda *_: 3)
    (tmp_path / "models.toml").write_text("[caps.run]\nall = 5\n", "utf-8")
    assert run(Modeler(delay=0.1)) == 1
    client = Modeler()
    assert (run(client), len(client.asked)) == (0, 1)


def test_damaged_claims_are_asked_for_again(workspace: Path, run: Run) -> None:
    run(Modeler())
    (workspace / "topics.json").unlink()
    for number, answer in enumerate(sorted((workspace / "topic_answers").iterdir())):
        answer.write_text("{" if number % 2 else '{"topics": []}', "utf-8")
    client = Modeler()
    assert (run(client), len(client.asked)) == (0, 4)


def test_a_tree_that_cannot_be_written_is_an_error(
    workspace: Path, run: Run, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(text: str, file: Path) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(topic_build, "save", refuse)
    assert run(Modeler()) == 1
    assert "cannot write" in capsys.readouterr().err
    (end,) = events(workspace, "topic.build.end")
    assert (end["claims"], end["finished"]) == (25, False)
