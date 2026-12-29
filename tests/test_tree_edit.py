"""Reading and changing a topic tree the way the app's page does it, over HTTP."""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fake_model import fake_app
from fastapi.testclient import TestClient

from interviewer import tree_edit
from interviewer.config import load_config
from interviewer.ingest import content_hash, ingest, locked_files
from interviewer.logs import setup_logging
from interviewer.server import HOST
from interviewer.tree import load_tree, shape_problems, synthetic_tree

URL = f"http://{HOST}:8760"
Json = dict[str, Any]


@pytest.fixture
def content_dir(tmp_path: Path) -> Path:
    setup_logging(load_config().settings)
    return tmp_path / "ai-interviewer-data" / "content"


@pytest.fixture
def workspace(tmp_path: Path, content_dir: Path) -> Path:
    """A made up tree with two levels, and the file that its claims are about."""
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "synthetic.md").write_text("word\n" * 600 + "\nend\n", "utf-8")
    workspace = ingest(docs, content_dir).workspace
    with locked_files(workspace) as files:
        made_from = content_hash(files)
    tree = synthetic_tree(1, levels=2).model_copy(
        update={"content_hash": made_from, "level_shares": (80, 20)}
    )
    (workspace / "topics.json").write_text(tree.model_dump_json(exclude_none=True), "utf-8")
    return workspace


@pytest.fixture
def page(content_dir: Path) -> TestClient:
    return TestClient(fake_app(), base_url=URL, headers={"origin": URL})


def read(page: TestClient, workspace: Path) -> Json:
    response = page.get(f"/api/trees/{workspace.name}")
    assert response.status_code == 200
    view: Json = response.json()
    return view


def put(page: TestClient, workspace: Path, view: Json, status: int = 200) -> Json:
    """Send a tree back as it was read, with the changes made to it."""
    edit = {"version": view["version"], "tree": view["tree"]}
    response = page.put(f"/api/trees/{workspace.name}", json=edit)
    assert response.status_code == status, response.text
    answer: Json = response.json()
    return answer


def events(content_dir: Path) -> list[Json]:
    log = content_dir.parent / "logs" / "interviewer.log"
    return [json.loads(line) for line in log.read_text("utf-8").splitlines()]


def test_edits_are_saved_and_the_weights_still_add_to_100(
    page: TestClient, workspace: Path, content_dir: Path
) -> None:
    file = workspace / "topics.json"
    before = file.read_bytes()
    assert page.get("/api/trees").json() == [workspace.name]
    view = read(page, workspace)
    assert view["problems"] == []
    assert view["tree"]["needs_review"] is True  # as for all new content

    topics = view["tree"]["topics"]
    topics[0]["title"] = "My title"
    topics[0]["claims"][0]["text"] = "Private words"
    topics[1]["importance"] = 3
    view["tree"].update(level_shares=[75, 25], needs_review=False)
    saved = put(page, workspace, view)
    assert saved["tree"] == view["tree"]
    assert saved["version"] != view["version"]
    assert sum(saved["weights"].values()) == pytest.approx(100)
    assert saved["shares"] == [75, 25]
    # The main topics share 75 points, and one of them counts for 3.
    parts = len(topics) + 2
    assert saved["weights"]["A"] == pytest.approx(75 / parts)
    assert read(page, workspace) == saved
    assert shape_problems(load_tree(file)) == []

    # A second change is made from the answer to the first. Each earlier tree is kept.
    second = file.read_bytes()
    saved["tree"]["topics"][0]["title"] = "Another title"
    put(page, workspace, saved)
    earlier = workspace / "topic_versions"
    assert (earlier / "0001.json").read_bytes() == before
    assert (earlier / "0002.json").read_bytes() == second

    edits = [event for event in events(content_dir) if event["event"] == "tree.edit"]
    assert [edit["needs_review"] for edit in edits] == [False, False]
    assert "Private" not in str(events(content_dir))


def test_a_tree_without_shares_of_its_own_comes_with_the_default(
    page: TestClient, workspace: Path
) -> None:
    file = workspace / "topics.json"
    tree = json.loads(file.read_text("utf-8"))
    del tree["level_shares"]
    file.write_text(json.dumps(tree), "utf-8")
    view = read(page, workspace)
    assert view["tree"]["level_shares"] is None
    assert view["shares"] == [80, 20]
    assert view["default_shares"]["3"] == [62, 31, 7]
    assert "5" not in view["default_shares"]


def drop_the_subtopics(tree: Json) -> None:
    for topic in tree["topics"]:
        topic["subtopics"] = []


def test_the_default_shares_are_proposed_when_the_number_of_levels_changes(
    page: TestClient, workspace: Path
) -> None:
    view = read(page, workspace)
    drop_the_subtopics(view["tree"])
    assert put(page, workspace, view)["tree"]["level_shares"] == [100]


def test_shares_that_were_changed_with_the_levels_are_checked_and_not_replaced(
    page: TestClient, workspace: Path
) -> None:
    view = read(page, workspace)
    drop_the_subtopics(view["tree"])
    view["tree"]["level_shares"] = [70, 30]
    assert "2 shares, but the tree has 1 levels" in put(page, workspace, view, 422)["error"]


def first_claim(tree: Json) -> Json:
    claim: Json = tree["topics"][0]["claims"][0]
    return claim


def source(file: str, first: int, last: int) -> Callable[[Json], object]:
    new = {"file": file, "first_line": first, "last_line": last}
    return lambda tree: first_claim(tree).update(source=new)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda tree: tree.update(level_shares=[75, 20]), "level_shares adds to 95, must be 100"),
        (lambda tree: tree["topics"][0].update(claims=[]), "0 claims, must be 5 to 15"),
        (lambda tree: tree["topics"].clear(), "0 topics, must be 3 to 8"),
        (lambda tree: first_claim(tree).update(id="B-c1"), "B-c1 is used more than once"),
        (source("other.md", 1, 1), "A-c1: other.md has no text at lines 1 to 1"),
        (source("synthetic.md", 602, 603), "A-c1: synthetic.md has no text at lines 602 to 603"),
        (source("synthetic.md", 601, 601), "has no text at lines 601 to 601"),  # an empty line
        (
            lambda tree: first_claim(tree).update(source={"file": "none.pdf", "page": 999}),
            "A-c1: its source must be lines of a file",
        ),
        (
            lambda tree: first_claim(tree).update(source={"file": "synthetic.md", "seconds": 1.5}),
            "A-c1: its source must be lines of a file",
        ),
        (
            lambda tree: tree["topics"][1]["claims"][0].update(text="statement  a-C1"),
            "B-c1: says the same as A-c1",
        ),
        (lambda tree: tree["topics"][0].update(importance=0), "tree.topics[0].importance: "),
        (lambda tree: first_claim(tree).update(text=" "), "tree.topics[0].claims[0].text: "),
        (lambda tree: tree.update(more=1), "tree.more: "),
    ],
)
def test_an_edit_that_breaks_a_rule_is_refused_with_the_reason(
    page: TestClient,
    workspace: Path,
    content_dir: Path,
    change: Callable[[Json], object],
    problem: str,
) -> None:
    before = (workspace / "topics.json").read_bytes()
    view = read(page, workspace)
    change(view["tree"])
    assert problem in put(page, workspace, view, 422)["error"]
    assert (workspace / "topics.json").read_bytes() == before
    assert not (workspace / "topic_versions").exists()
    assert events(content_dir)[-1]["event"] == "tree.edit.refused"


def test_a_change_to_an_older_version_is_refused(page: TestClient, workspace: Path) -> None:
    view = read(page, workspace)
    put(page, workspace, view)
    first_claim(view["tree"])["text"] = "From another tab"
    assert "changed somewhere else" in put(page, workspace, view, 409)["error"]
    assert "From another tab" not in (workspace / "topics.json").read_text("utf-8")


def test_the_page_cannot_change_what_the_tree_was_made_from(
    page: TestClient, workspace: Path
) -> None:
    view = read(page, workspace)
    made_from = view["tree"]["content_hash"]
    view["tree"]["content_hash"] = "other"
    assert put(page, workspace, view)["tree"]["content_hash"] == made_from


def test_a_tree_of_other_content_is_refused(
    tmp_path: Path, page: TestClient, workspace: Path, content_dir: Path
) -> None:
    view = read(page, workspace)
    (tmp_path / "docs" / "synthetic.md").write_text("new\n" * 600, "utf-8")
    ingest(tmp_path / "docs", content_dir)
    response = page.get(f"/api/trees/{workspace.name}")
    assert response.status_code == 409
    assert "not made from the content as it is now" in response.json()["error"]
    assert "as it is now" in put(page, workspace, view, 409)["error"]


def test_a_tree_that_was_broken_by_hand_is_shown_with_its_problems(
    page: TestClient, workspace: Path
) -> None:
    file = workspace / "topics.json"
    tree = json.loads(file.read_text("utf-8"))
    pool = tree["topics"][0]["claims"]
    right = [dict(claim) for claim in pool]
    pool[0]["source"] = {"file": "none.pdf", "page": 1}
    pool[1]["text"] = pool[2]["text"]
    file.write_text(json.dumps({**tree, "level_shares": [100]}), "utf-8")
    view = read(page, workspace)
    assert view["weights"] == {}
    assert view["shares"] == []
    shares, page_source, repeated = view["problems"]
    assert "level shares: level_shares has 1 shares" in shares
    assert page_source == "A-c1: its source must be lines of a file"
    assert repeated == "A-c3: says the same as A-c2"
    view["tree"]["level_shares"] = [80, 20]
    view["tree"]["topics"][0]["claims"] = right
    assert put(page, workspace, view)["problems"] == []


@pytest.mark.parametrize("name", ["none", "..", "%2e%2e", "..%5Ccontent", "C:"])
def test_only_the_trees_of_the_workspaces_can_be_opened(
    page: TestClient, workspace: Path, name: str
) -> None:
    (workspace.parents[1] / "topics.json").write_text("{}", "utf-8")
    assert page.get(f"/api/trees/{name}").status_code == 404


def link(folder: Path, target: Path) -> None:
    if sys.platform == "win32":  # a junction, which needs no special rights, unlike a symlink
        import _winapi

        _winapi.CreateJunction(str(target), str(folder))
    else:
        folder.symlink_to(target, target_is_directory=True)


def test_a_workspace_that_is_a_link_is_not_opened(
    tmp_path: Path, page: TestClient, workspace: Path
) -> None:
    view = read(page, workspace)
    outside = tmp_path / "outside"
    workspace.rename(outside)
    link(workspace, outside)
    before = (outside / "topics.json").read_bytes()
    assert page.get("/api/trees").json() == []
    assert page.get(f"/api/trees/{workspace.name}").status_code == 404
    put(page, workspace, view, 404)
    assert (outside / "topics.json").read_bytes() == before


def test_earlier_trees_are_not_kept_through_a_link(
    tmp_path: Path, page: TestClient, workspace: Path
) -> None:
    before = (workspace / "topics.json").read_bytes()
    outside = tmp_path / "outside"
    outside.mkdir()
    link(workspace / "topic_versions", outside)
    assert "is a link" in put(page, workspace, read(page, workspace), 409)["error"]
    assert list(outside.iterdir()) == []
    assert (workspace / "topics.json").read_bytes() == before


def test_there_are_no_trees_before_the_first_ingest(page: TestClient) -> None:
    assert page.get("/api/trees").json() == []


@pytest.mark.parametrize("origin", ["https://example.com", "null", None])
def test_another_web_site_cannot_change_a_tree(
    page: TestClient, workspace: Path, content_dir: Path, origin: str | None
) -> None:
    before = (workspace / "topics.json").read_bytes()
    view = read(page, workspace)
    headers = {"origin": origin} if origin else {}
    other = TestClient(fake_app(), base_url=URL, headers=headers)
    view["tree"]["needs_review"] = False
    assert "own page" in put(other, workspace, view, 403)["error"]
    assert (workspace / "topics.json").read_bytes() == before
    assert events(content_dir)[-1]["event"] == "http.refused"


def test_a_tree_that_cannot_be_written_stays_as_it_was(
    page: TestClient, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(text: str, file: Path) -> None:
        raise PermissionError(13, "Permission denied")

    before = (workspace / "topics.json").read_bytes()
    view = read(page, workspace)
    monkeypatch.setattr(tree_edit, "save", refuse)
    assert "Permission denied" in put(page, workspace, view, 409)["error"]
    assert (workspace / "topics.json").read_bytes() == before


def test_a_tree_that_cannot_be_read_is_explained(page: TestClient, workspace: Path) -> None:
    file = workspace / "topics.json"
    file.write_text("{", "utf-8")
    response = page.get(f"/api/trees/{workspace.name}")
    assert response.status_code == 409
    assert "is not a topic tree" in response.json()["error"]
    file.unlink()
    file.mkdir()  # reading it fails
    response = page.get(f"/api/trees/{workspace.name}")
    assert response.status_code == 409
    assert "cannot read" in response.json()["error"]
