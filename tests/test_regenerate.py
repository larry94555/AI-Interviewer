"""Having Claude write a topic again the way the app's page does it, over HTTP."""

import json
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, ScriptedAnswer, fake_app
from fastapi.testclient import TestClient
from test_tree_edit import Json, events, put, read

from interviewer import regenerate
from interviewer.config import load_config
from interviewer.ingest import content_hash, ingest, locked_files
from interviewer.logs import setup_logging
from interviewer.server import HOST
from interviewer.tree import load_tree, shape_problems

URL = f"http://{HOST}:8760"
Change = Callable[[Json], object]


def claims(name: str, count: int = 5, file: str = "a/one.md") -> list[Json]:
    return [
        {
            "text": f"{name} {n}",
            "file": file,
            "first_line": n,
            "last_line": n,
            "difficulty": "easy",
        }
        for n in range(1, count + 1)
    ]


def below(*levels: int) -> list[Json]:
    return [
        {"level": level, "title": f"New {n}", "claims": claims(f"Below {n}")}
        for n, level in enumerate(levels, start=1)
    ]


class Writer(FakeModelClient):
    """Sums up, and writes 5 claims for the topic, with no topics below it.

    ``changes`` are made to its new topics, one after the other.
    """

    def __init__(self, *changes: Change | None, delay: float = 0) -> None:
        super().__init__({}, delay)
        self.changes = iter(changes)
        self.asked: list[str] = []  # for a topic

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        self.prompts.append((role, prompt))
        if role == "chunk_summarizer":
            return {"summary": "About one." if "a/one.md" in prompt else "About two.", "points": []}
        self.asked.append(prompt)
        answer: dict[str, Any] = {"claims": claims("New"), "below": []}
        change = next(self.changes, None)
        if change:
            change(answer)
        return answer


@pytest.fixture
def content_dir(tmp_path: Path) -> Path:
    setup_logging(load_config().settings)
    return tmp_path / "ai-interviewer-data" / "content"


@pytest.fixture
def workspace(tmp_path: Path, content_dir: Path) -> Path:
    """A tree that the user has changed: A with A.1 and A.2, B and C. Only B is about b/two.md."""
    for name in ("a/one.md", "b/two.md"):  # each is a part of its own
        file = tmp_path / "docs" / name
        file.parent.mkdir(parents=True)
        file.write_text(f"# {name}\n" + "word\n" * 4 + "\n" + "word\n" * 2500, "utf-8")
    workspace = ingest(tmp_path / "docs", content_dir).workspace
    with locked_files(workspace) as files:
        made_from = content_hash(files)

    def topic(id_: str, *subtopics: Json, file: str = "a/one.md", **more: Any) -> Json:
        pool = [
            {
                "id": f"{id_}-c{n}",
                "text": claim["text"],
                "source": {key: claim[key] for key in ("file", "first_line", "last_line")},
                "difficulty": "hard",
            }
            for n, claim in enumerate(claims(f"Old {id_}", file=file), start=1)
        ]
        title = f"My {id_}"
        return {"id": id_, "title": title, "claims": pool, "subtopics": list(subtopics), **more}

    tree = {
        "topics": [
            topic("A", topic("A.1"), topic("A.2"), importance=3),
            topic("B", file="b/two.md"),
            topic("C"),
        ],
        "level_shares": [75, 25],
        "content_hash": made_from,
        "needs_review": False,
    }
    (workspace / "topics.json").write_text(json.dumps(tree), "utf-8")
    return workspace


Open = Callable[[Writer], TestClient]


@pytest.fixture
def open_page() -> Iterator[Open]:
    """The page of a running app: what it starts goes on until the end of the test."""
    pages = []

    def open_page(client: Writer) -> TestClient:
        page = TestClient(fake_app(client), base_url=URL, headers={"origin": URL})
        page.__enter__()
        pages.append(page)
        return page

    yield open_page
    for page in pages:
        page.__exit__(None, None, None)


def start(page: TestClient, workspace: Path, topic: str, status: int = 202, **more: Any) -> Json:
    wanted = {"version": read(page, workspace)["version"], "topic": topic, **more}
    response = page.post(f"/api/trees/{workspace.name}/regeneration", json=wanted)
    assert response.status_code == status, response.text
    answer: Json = response.json()
    return answer


def state(page: TestClient, workspace: Path) -> Any:
    response = page.get(f"/api/trees/{workspace.name}/regeneration")
    assert response.status_code == 200
    return response.json()


def finish(page: TestClient, workspace: Path) -> Json:
    give_up = time.monotonic() + 20
    while time.monotonic() < give_up:
        now: Json = state(page, workspace)
        if now["step"] in ("done", "failed"):
            return now
        time.sleep(0.01)
    raise AssertionError(f"still {now}")


def write_again(page: TestClient, workspace: Path, topic: str) -> Json:
    start(page, workspace, topic)
    return finish(page, workspace)


def test_a_topic_is_written_again_and_the_rest_stays(
    open_page: Open, workspace: Path, content_dir: Path
) -> None:
    client = Writer(lambda answer: answer.update(below=below(3, 3)))
    page = open_page(client)
    file = workspace / "topics.json"
    before, old = file.read_bytes(), read(page, workspace)["tree"]
    assert state(page, workspace) is None
    assert start(page, workspace, "A.1") == {"topic": "A.1", "step": "reading", "error": None}
    assert finish(page, workspace) == {"topic": "A.1", "step": "done", "error": None}

    view = read(page, workspace)
    new = view["tree"]
    written = new["topics"][0]["subtopics"][0]
    assert written["title"] == "My A.1"  # the user's title says what it is about
    assert [claim["text"] for claim in written["claims"]] == [f"New {n}" for n in range(1, 6)]
    assert [(topic["id"], topic["title"]) for topic in written["subtopics"]] == [
        ("A.1.1", "New 1"),
        ("A.1.2", "New 2"),
    ]
    assert written["subtopics"][1]["claims"][0] == {
        "id": "A.1.2-c1",
        "text": "Below 2 1",
        "source": {"file": "a/one.md", "first_line": 1, "last_line": 1},
        "difficulty": "easy",
    }
    # There is a third level now, so the default shares are proposed.
    assert new["level_shares"] == [62, 31, 7]
    assert sum(view["weights"].values()) == pytest.approx(100)
    assert new["needs_review"] is True
    # All else is as it was, the importance too.
    old["topics"][0]["subtopics"][0] = written
    assert new["topics"] == old["topics"]
    assert shape_problems(load_tree(file)) == []
    assert (workspace / "topic_versions" / "0001.json").read_bytes() == before

    # Only the part that the topic is about is summed up and given.
    (asked,) = client.asked
    assert [role for role, _ in client.prompts] == ["chunk_summarizer", "topic_modeler"]
    assert "About one." in asked and "About two." not in asked
    assert "A.1 My A.1 (level 2)\n  - Old A.1 1\n" in asked and "  - Old B 5\n" in asked
    assert asked.endswith(
        "Write topic A.1 again, which is at level 2. At most 55 topics below it, and none below "
        "level 4."
    )
    (folder,) = set(client.read_folders)
    assert folder and not folder.exists()
    (event,) = [entry for entry in events(content_dir) if entry["event"] == "tree.regenerate"]
    assert (event["topic"], event["topics"], event["error"]) == ("A.1", 3, None)
    assert "Old A" not in str(events(content_dir))


def test_shares_that_still_fit_are_kept(open_page: Open, workspace: Path) -> None:
    client = Writer(lambda answer: answer.update(below=below(2, 2, 2)))
    page = open_page(client)
    assert write_again(page, workspace, "A")["step"] == "done"
    view = read(page, workspace)
    assert view["tree"]["level_shares"] == [75, 25]
    assert view["tree"]["topics"][0]["importance"] == 3
    # A counts three times: 3 parts of 5. B and C have no subtopics, so they keep both levels.
    assert view["weights"]["A"] == pytest.approx(45)
    assert view["weights"]["B"] == pytest.approx(20)


def test_a_second_try_asks_claude_again_and_a_level_can_go(
    open_page: Open, workspace: Path
) -> None:
    client = Writer()
    page = open_page(client)
    assert write_again(page, workspace, "C")["step"] == "done"
    assert write_again(page, workspace, "A")["step"] == "failed"  # it repeats C, three times
    client.changes = iter([lambda answer: answer.update(claims=claims("Other"))] * 2)
    for _ in range(2):  # the same answer is asked for twice, and not taken from a file
        asked = len(client.asked)
        assert write_again(page, workspace, "A")["step"] == "done"
        assert len(client.asked) == asked + 1
    assert read(page, workspace)["tree"]["level_shares"] == [100]


def test_ids_that_are_in_use_elsewhere_are_not_given_again(
    open_page: Open, workspace: Path
) -> None:
    page = open_page(Writer())
    view = read(page, workspace)
    a, b, _ = view["tree"]["topics"]
    moved = a["claims"][0]
    a["claims"][0] = {**moved, "id": "A-c9", "text": "Mine"}
    b["claims"].append(moved)  # with its id, A-c1
    put(page, workspace, view)
    assert write_again(page, workspace, "A")["step"] == "done"
    pool = read(page, workspace)["tree"]["topics"][0]["claims"]
    assert [claim["id"] for claim in pool] == ["A-c2", "A-c3", "A-c4", "A-c5", "A-c6"]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda a: a["claims"].pop(), "A.1 'My A.1': 4 usable claims, must be 5 to 15"),
        (lambda a: a["claims"][0].update(text="old  b 1"), "4 usable claims"),
        (lambda a: a["claims"][0].update(first_line=6, last_line=6), "4 usable claims"),
        (lambda a: a.update(below=below(3)), "A.1 'My A.1': 1 subtopics, must be 2 to 8"),
        (lambda a: a.update(below=below(4, 4)), "level 4 cannot follow level 2"),
        (lambda a: a.update(below=below(2, 2)), "level 2 cannot follow level 2"),
        (lambda a: a.update(below=below(3, 4, 5)), "levels go from 3 to 4"),
        (lambda a: a.update(below=[*below(3), *below(3)]), "the same as one beside it"),
        (lambda a: a.update(below=[{**below(3)[0], "title": " "}]), "a title is empty"),
        (lambda a: a.update(below=below(*[3] * 56)), "56 topics below it, must be at most 55"),
        (lambda a: a.pop("below"), "below: Field required"),
    ],
)
def test_an_answer_that_breaks_a_rule_is_asked_for_again(
    open_page: Open, workspace: Path, content_dir: Path, change: Change, problem: str
) -> None:
    client = Writer(change)
    page = open_page(client)
    assert write_again(page, workspace, "A.1")["step"] == "done"
    _, again = client.asked
    assert again.startswith("That answer cannot be used:")
    assert problem in again
    event = events(content_dir)
    assert [e["retries"] for e in event if e["event"] == "tree.regenerate"] == [1]


def test_the_same_title_can_be_used_under_another_topic(open_page: Open, workspace: Path) -> None:
    def change(answer: Json) -> None:
        answer["below"] = below(2, 3, 3, 2, 3, 3)
        answer["below"][4]["title"] = answer["below"][1]["title"]

    page = open_page(Writer(change))
    assert write_again(page, workspace, "A")["step"] == "done"
    assert list(read(page, workspace)["weights"])[:7] == [
        *("A", "A.1", "A.1.1", "A.1.2", "A.2", "A.2.1", "A.2.2"),
    ]


def edit_meanwhile(page: TestClient, workspace: Path, change: Change) -> Change:
    """Saves a change of the user, as another tab does, while Claude writes."""
    view = read(page, workspace)

    def edit(_: Json) -> None:
        change(view["tree"])
        other = TestClient(fake_app(), base_url=URL, headers={"origin": URL})
        put(other, workspace, view)

    return edit


def test_changes_to_other_topics_meanwhile_are_kept(open_page: Open, workspace: Path) -> None:
    client = Writer()
    page = open_page(client)

    def change(tree: Json) -> None:
        tree["topics"][1]["title"] = "Better B"
        tree["topics"][0]["importance"] = 5

    client.changes = iter([edit_meanwhile(page, workspace, change)])
    assert write_again(page, workspace, "A")["step"] == "done"
    a, b, _ = read(page, workspace)["tree"]["topics"]
    assert (a["claims"][0]["text"], b["title"]) == ("New 1", "Better B")
    assert a["importance"] == 5


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (
            lambda tree: tree["topics"][0]["subtopics"][0].update(title="Mine"),
            "Topic A.1 was changed while Claude wrote it again",
        ),
        (
            lambda tree: tree["topics"][0].update(subtopics=[]),
            "Topic A.1 was changed while Claude wrote it again",
        ),
        (
            lambda tree: tree["topics"][1]["claims"][0].update(text="new 1"),
            "B-c1: says the same as A.1-c1",
        ),
    ],
)
def test_a_change_meanwhile_that_does_not_go_with_it_wins(
    open_page: Open, workspace: Path, change: Change, problem: str
) -> None:
    client = Writer()
    page = open_page(client)
    client.changes = iter([edit_meanwhile(page, workspace, change)])
    result = write_again(page, workspace, "A.1")
    assert result["step"] == "failed"
    assert problem in result["error"]
    assert "New 1" not in (workspace / "topics.json").read_text("utf-8")


def test_other_content_meanwhile_is_noticed(
    tmp_path: Path, open_page: Open, workspace: Path, content_dir: Path
) -> None:
    def read_in(_: Json) -> None:
        (tmp_path / "docs" / "a" / "one.md").write_text("new\n" * 20, "utf-8")
        ingest(tmp_path / "docs", content_dir)

    before = (workspace / "topics.json").read_bytes()
    page = open_page(Writer(read_in))
    assert "as it is now" in write_again(page, workspace, "A")["error"]
    assert (workspace / "topics.json").read_bytes() == before


def test_a_new_tree_of_other_content_meanwhile_is_noticed(
    tmp_path: Path, open_page: Open, workspace: Path, content_dir: Path
) -> None:
    """The topic itself is the same in both trees, and its lines exist in both."""
    file = workspace / "topics.json"

    def replace(_: Json) -> None:
        with (tmp_path / "docs" / "a" / "one.md").open("a", encoding="utf-8") as source:
            source.write("more\n")
        ingest(tmp_path / "docs", content_dir)
        with locked_files(workspace) as files:
            tree = {**json.loads(file.read_text("utf-8")), "content_hash": content_hash(files)}
        file.write_text(json.dumps(tree), "utf-8")

    page = open_page(Writer(replace))
    assert (
        "was replaced by another one while Claude wrote topic A"
        in write_again(page, workspace, "A")["error"]
    )
    assert "New 1" not in file.read_text("utf-8")


@pytest.mark.parametrize("before", [None, []])
def test_a_new_tree_that_leaves_out_other_lines_meanwhile_is_noticed(
    open_page: Open, workspace: Path, before: list[Json] | None
) -> None:
    """The content and the topic are the same, but the new claims are about lines now left out."""
    file = workspace / "topics.json"
    tree = json.loads(file.read_text("utf-8"))
    if before is not None:
        file.write_text(json.dumps({**tree, "left_out": before}), "utf-8")
    left_out = [{"file": "a/one.md", "first_line": 1, "last_line": 5}]
    replaced = json.dumps({**tree, "left_out": left_out})
    page = open_page(Writer(lambda _: file.write_text(replaced, "utf-8")))
    error = write_again(page, workspace, "A")["error"]
    assert "was replaced by another one while Claude wrote topic A" in error
    assert file.read_text("utf-8") == replaced


def about_two(answer: Json) -> None:
    answer["claims"][0].update(file="b/two.md")


def test_no_claim_is_about_lines_that_were_left_out(open_page: Open, workspace: Path) -> None:
    file = workspace / "topics.json"
    left_out = [{"file": "b/two.md", "first_line": 1, "last_line": 2506}]
    file.write_text(
        json.dumps({**json.loads(file.read_text("utf-8")), "left_out": left_out}), "utf-8"
    )
    client = Writer(about_two)
    page = open_page(client)
    assert write_again(page, workspace, "A")["step"] == "done"
    first, again = client.asked
    assert 'no claim is about these lines:\n- "b/two.md", lines 1 to 2506\n' in first
    assert "4 usable claims" in again
    # The page cannot change it.
    view = read(page, workspace)
    view["tree"]["left_out"] = []
    assert put(page, workspace, view)["tree"]["left_out"] == left_out


@pytest.mark.parametrize("used", [True, False])
def test_an_older_tree_only_gets_claims_about_parts_that_it_uses(
    open_page: Open, workspace: Path, used: bool
) -> None:
    client = Writer(about_two)
    page = open_page(client)
    if not used:
        view = read(page, workspace)
        for claim in view["tree"]["topics"][1]["claims"]:
            claim["source"]["file"] = "a/one.md"
        put(page, workspace, view)
    assert write_again(page, workspace, "A")["step"] == "done"
    assert len(client.asked) == (1 if used else 2)


def test_a_failure_leaves_the_tree_as_it_was_and_can_be_tried_again(
    open_page: Open, workspace: Path, content_dir: Path
) -> None:
    before = (workspace / "topics.json").read_bytes()
    page = open_page(Writer(*[lambda answer: answer["claims"].clear()] * 3))
    result = write_again(page, workspace, "A")
    assert result["step"] == "failed"
    assert "no usable new version of topic A in 3 attempts" in result["error"]
    assert events(content_dir)[-1]["event"] == "tree.regenerate"
    assert events(content_dir)[-1]["error"] == "UnusableAnswer"
    assert (workspace / "topics.json").read_bytes() == before
    assert write_again(page, workspace, "A")["step"] == "done"


def test_each_one_is_a_run_for_the_usage_caps(
    tmp_path: Path, open_page: Open, workspace: Path
) -> None:
    (tmp_path / "models.toml").write_text("[caps.run]\nall = 1\n", "utf-8")
    page = open_page(Writer())
    assert "Stopped before the next Claude call" in write_again(page, workspace, "A")["error"]
    assert write_again(page, workspace, "A")["step"] == "done"  # the summary was saved


def test_an_error_in_the_app_does_not_leave_the_page_waiting(
    open_page: Open, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> None:
        raise RuntimeError("a mistake")

    monkeypatch.setattr(regenerate, "save_topic", broken)
    page = open_page(Writer())
    assert "Something went wrong in the app" in write_again(page, workspace, "A")["error"]


def test_one_at_a_time_and_none_after_the_end_of_the_app(workspace: Path) -> None:
    before = (workspace / "topics.json").read_bytes()
    client = Writer(delay=60)
    with TestClient(fake_app(client), base_url=URL, headers={"origin": URL}) as page:
        start(page, workspace, "A")
        assert "is writing topic A of this" in start(page, workspace, "B", 409)["error"]
        give_up = time.monotonic() + 20
        while not client.prompts and time.monotonic() < give_up:
            time.sleep(0.01)
        assert state(page, workspace)["step"] == "summarizing"
        ended = time.monotonic()
    assert time.monotonic() - ended < 10
    (folder,) = client.read_folders
    assert folder and not folder.exists()
    assert (workspace / "topics.json").read_bytes() == before


@pytest.mark.parametrize("step", ["copy_content", "save_topic"])
def test_the_end_of_the_app_waits_for_what_cannot_be_stopped(
    workspace: Path, content_dir: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """While it copies, nothing is saved and no copy stays. While it saves, that is finished."""
    begun, ended = threading.Event(), threading.Event()
    real = getattr(regenerate, step)

    def slow(*args: Any) -> Any:
        begun.set()
        time.sleep(0.5)  # the app ends in here
        result = real(*args)
        ended.set()
        return result

    monkeypatch.setattr(regenerate, step, slow)
    folders = []
    make = tempfile.TemporaryDirectory

    def temporary(**options: Any) -> Any:
        folders.append(make(**options))
        return folders[-1]

    monkeypatch.setattr(tempfile, "TemporaryDirectory", temporary)
    client = Writer()
    with TestClient(fake_app(client), base_url=URL, headers={"origin": URL}) as page:
        start(page, workspace, "A")
        assert begun.wait(20)
        assert not ended.is_set()
    assert ended.is_set()
    saved = step == "save_topic"
    assert ("New 1" in (workspace / "topics.json").read_text("utf-8")) is saved
    assert bool(client.prompts) is saved
    (folder,) = folders
    assert not Path(folder.name).exists()
    end = events(content_dir)[-1]
    assert (end["event"], end["error"]) == ("tree.regenerate", None if saved else "stopped")


def test_what_cannot_be_done_is_refused_at_once(open_page: Open, workspace: Path) -> None:
    client = Writer()
    page = open_page(client)
    assert "no topic 'Z'" in start(page, workspace, "Z", 404)["error"]
    assert "changed somewhere else" in start(page, workspace, "A", 409, version="old")["error"]
    assert "not a topic to write again" in start(page, workspace, "A", 422, more=1)["error"]
    url = f"/api/trees/{workspace.name}/regeneration"
    assert page.post(url, json={}, headers={"origin": "https://example.com"}).status_code == 403
    wanted = {"version": "", "topic": "A"}
    assert page.post("/api/trees/none/regeneration", json=wanted).status_code == 404

    file = workspace / "topics.json"
    file.write_text(file.read_text("utf-8").replace("[75, 25]", "[75]"), "utf-8")
    error = start(page, workspace, "A", 422)["error"]
    assert error.startswith("Correct these problems of the topic tree first:\n  level shares")
    assert client.prompts == []
    assert state(page, workspace) is None
