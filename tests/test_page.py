"""The app's page in a real browser, with the real server and a stand-in for Claude."""

import asyncio
import json
import re
import socket
import sys
import threading
import time
import tomllib
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_model import FakeModelClient, FakeModelSession, ScriptedAnswer, fake_app
from playwright.sync_api import (
    Browser,
    Dialog,
    Locator,
    Page,
    Route,
    WebSocketRoute,
    expect,
    sync_playwright,
)
from test_grader import Grader
from test_pipeline import reject_once
from test_regenerate import Writer, below, content_dir, workspace  # noqa: F401 (fixtures)
from test_results import write_results
from test_tree_edit import Json

from interviewer import microphone, server, speech, turns
from interviewer.controller import LiveInterview
from interviewer.model import ModelError
from interviewer.pipeline import Pipeline
from interviewer.server import HOST, new_server
from interviewer.speech import Heard, Recognizer
from interviewer.voice import VoiceError


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        # Edge is part of Windows. Elsewhere it is the browser that Playwright installs.
        channel = "msedge" if sys.platform == "win32" else None
        browser = playwright.chromium.launch(channel=channel)
        yield browser
        browser.close()


@pytest.fixture
def writer() -> Writer:
    return Writer(lambda answer: answer.update(below=below(2, 2)), delay=0.2)


@pytest.fixture
def file(workspace: Path) -> Path:  # noqa: F811
    """The one topic tree that the app has: A with A.1 and A.2, B and C."""
    return workspace / "topics.json"


@pytest.fixture
def url(file: Path, writer: FakeModelClient) -> Iterator[str]:
    """The address of the running app."""
    with socket.create_server((HOST, 0)) as listener:
        server = new_server(fake_app(writer))
        thread = threading.Thread(target=server.run, args=([listener],))
        thread.start()
        yield f"http://{HOST}:{listener.getsockname()[1]}"
        server.should_exit = True
        thread.join(timeout=20)


@pytest.fixture
def page(browser: Browser, url: str) -> Iterator[Page]:
    page = browser.new_page()
    page.set_default_timeout(10_000)
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    yield page
    page.close()
    assert errors == []


def saved(file: Path) -> Json:
    tree: Json = json.loads(file.read_text("utf-8"))
    return tree


def show(page: Page, topic: str) -> None:
    page.locator("summary").filter(has=page.get_by_text(topic, exact=True)).click()


def points(page: Page) -> list[float]:
    texts = page.locator(".points").all_inner_texts()
    return [float(text.removesuffix(" points")) for text in texts]


def save(page: Page) -> None:
    page.get_by_role("button", name="Save").click()


def test_edits_and_shares_are_saved_and_the_points_follow(page: Page, file: Path) -> None:
    expect(page.locator("summary")).to_have_count(5)
    # A counts three times as much as B and C; what has no subtopics takes both levels.
    assert points(page) == [45, 7.5, 7.5, 20, 20]
    expect(page.get_by_role("button", name="Save")).to_be_disabled()

    show(page, "A")
    page.get_by_label("Claim A-c1", exact=True).fill("A <b>better</b> claim")
    page.get_by_label("Difficulty of A-c1").select_option("easy")
    page.get_by_label("Last line of A-c1").fill("3")
    page.get_by_label("Title of A", exact=True).fill("Core")
    page.get_by_label("Importance of A").fill("2")
    page.get_by_label("Points of level 1").fill("60")
    expect(page.locator("#shares")).to_contain_text("Total 85, must be 100")
    page.get_by_label("Points of level 2").fill("40")
    expect(page.locator("#shares")).to_contain_text(re.compile(r"Total 100$"))
    page.get_by_label("I have looked this topic tree over").check()
    expect(page.locator("#state")).to_contain_text("Not saved yet")
    save(page)
    expect(page.locator("#state")).to_have_text("Saved.")

    assert points(page) == [30, 10, 10, 25, 25]
    tree = saved(file)
    topic = tree["topics"][0]
    assert (topic["title"], topic["importance"]) == ("Core", 2)
    claim = {"id": "A-c1", "text": "A <b>better</b> claim", "difficulty": "easy"}
    source = {"file": "a/one.md", "first_line": 1, "last_line": 3}
    assert topic["claims"][0] == {**claim, "source": source}
    assert (tree["level_shares"], tree["needs_review"]) == ([60, 40], False)

    page.reload()
    expect(page.locator("summary").first).to_contain_text("Core")
    expect(page.get_by_label("I have looked this topic tree over")).to_be_checked()


def test_claims_and_topics_are_added_and_removed(page: Page, file: Path) -> None:
    show(page, "B")
    page.get_by_role("button", name="Add a claim to B").click()
    expect(page.get_by_label("Claim B-c6", exact=True)).to_be_focused()
    page.get_by_label("Claim B-c6", exact=True).fill("Another one")
    page.get_by_role("button", name="Remove claim B-c2").click()
    show(page, "A")
    page.on("dialog", lambda dialog: dialog.accept())
    show(page, "A.1")
    page.get_by_role("button", name="Remove topic A.1").click()
    save(page)
    # The server says which rule that breaks, and nothing that was typed is lost.
    expect(page.locator("#message")).to_contain_text("A 'My A': 1 subtopics, must be 2 to 8")
    show(page, "A.2")
    page.get_by_role("button", name="Remove topic A.2").click()
    save(page)
    expect(page.locator("#state")).to_have_text("Saved.")
    expect(page.locator("#message")).to_be_empty()

    tree = saved(file)
    assert [claim["id"][3:] for claim in tree["topics"][1]["claims"]] == ["1", "3", "4", "5", "6"]
    assert tree["topics"][0]["subtopics"] == []
    # One level is left, so its shares are proposed anew.
    assert tree["level_shares"] == [100]
    expect(page.get_by_label("Points of level 1")).to_have_value("100")
    expect(page.get_by_label("Points of level 2")).to_have_count(0)


def test_a_wrong_field_is_shown_and_not_sent(page: Page, file: Path) -> None:
    before = saved(file)
    show(page, "C")
    claim = page.get_by_label("Claim C-c1", exact=True)
    claim.fill(" ")
    show(page, "C")
    expect(claim).to_be_hidden()
    save(page)
    expect(claim).to_be_focused()  # its topic is opened again
    page.get_by_role("button", name="Discard changes").click()
    expect(claim).to_have_value("Old C 1")
    expect(page.get_by_role("button", name="Save")).to_be_disabled()
    assert saved(file) == before


def test_a_change_made_elsewhere_is_not_overwritten(page: Page, file: Path) -> None:
    show(page, "B")
    title = page.get_by_label("Title of B", exact=True)
    title.fill("Mine")
    other = saved(file)
    other["topics"][1]["title"] = "Theirs"
    file.write_text(json.dumps(other), "utf-8")
    save(page)
    expect(page.locator("#message")).to_contain_text("was changed somewhere else")
    expect(title).to_have_value("Mine")
    assert saved(file) == other
    page.get_by_role("button", name="Discard changes").click()
    expect(title).to_have_value("Theirs")


def test_claude_writes_a_topic_again(page: Page, file: Path, writer: Writer) -> None:
    show(page, "B")
    again = page.get_by_role("button", name="Write topic B again with Claude")
    page.once("dialog", lambda dialog: dialog.dismiss())
    again.click()
    title = page.get_by_label("Title of B", exact=True)
    title.fill("Changed")
    expect(again).to_be_disabled()  # it would not know of the change
    save(page)
    expect(page.locator("#state")).to_have_text("Saved.")
    assert writer.prompts == []

    asked: list[str] = []

    def accept(dialog: Dialog) -> None:
        asked.append(dialog.message)
        dialog.accept()

    page.once("dialog", accept)
    again.click()
    expect(page.locator("#state")).to_contain_text("Topic B is written again: ")
    expect(title).to_be_disabled()
    page.reload()  # it goes on, and the page follows it again
    expect(page.locator("#state")).to_contain_text("Topic B is written again: ")
    expect(page.locator("#state")).to_have_text("Topic B is written again.", timeout=20_000)
    assert "uses your Claude plan" in asked[0]
    expect(page.locator("summary")).to_have_count(7)
    assert sum(points(page)) == pytest.approx(100, abs=0.5)
    show(page, "B")
    expect(page.get_by_label("Claim B-c1", exact=True)).to_have_value("New 1")
    expect(title).to_be_enabled()
    expect(title).to_have_value("Changed")


@pytest.mark.parametrize("writer", [Writer(*[lambda answer: answer.update(claims=[])] * 3)])
def test_why_claude_could_not_write_it_is_shown(page: Page, file: Path) -> None:
    before = saved(file)
    show(page, "B")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Write topic B again with Claude").click()
    expect(page.locator("#message")).to_contain_text("Topic B was not written again: ")
    expect(page.get_by_label("Title of B", exact=True)).to_be_enabled()
    assert saved(file) == before


def test_another_tree_can_be_picked(page: Page, file: Path) -> None:
    name = file.parent.name
    other = file.parent.with_name("zebra")
    other.mkdir()
    (other / "topics.json").write_text("not a tree", "utf-8")
    page.reload()
    show(page, "B")
    page.get_by_label("Title of B", exact=True).fill("Changed")
    picker = page.get_by_label("Content")
    page.once("dialog", lambda dialog: dialog.dismiss())
    picker.select_option("zebra")
    expect(picker).to_have_value(name)
    page.once("dialog", lambda dialog: dialog.accept())
    picker.select_option("zebra")
    expect(page.locator("#message")).not_to_be_empty()
    expect(page.locator("#tree")).to_be_hidden()
    picker.select_option(name)
    expect(page.get_by_label("Title of A", exact=True)).to_have_value("My A")
    expect(page.locator("#message")).to_be_empty()


def test_the_rules_that_a_tree_breaks_are_shown_and_can_be_corrected(
    page: Page, file: Path
) -> None:
    tree = saved(file)
    file.write_text(json.dumps({**tree, "level_shares": [100]}), "utf-8")
    page.reload()
    expect(page.locator("#message")).to_contain_text("This topic tree breaks some rules")
    page.get_by_label("Points of level 1").fill("70")
    page.get_by_label("Points of level 2").fill("30")
    save(page)
    expect(page.locator("#state")).to_have_text("Saved.")
    assert saved(file)["level_shares"] == [70, 30]


def test_without_a_tree_the_page_says_how_to_make_one(page: Page, file: Path) -> None:
    file.unlink()
    page.reload()
    expect(page.locator("#none")).to_be_visible()
    expect(page.locator("#pick")).to_be_hidden()


def test_a_topic_that_is_done_while_the_page_loads_is_shown(page: Page, file: Path) -> None:
    show(page, "B")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Write topic B again with Claude").click()
    expect(page.locator("#state")).to_contain_text("Topic B is written again: ")
    address = f"{page.url}api/trees/{file.parent.name}"
    asked: list[str] = []

    def hold_the_second(route: Route) -> None:
        asked.append(route.request.url)
        give_up = time.monotonic() + 20
        while len(asked) == 2 and time.monotonic() < give_up:
            with urllib.request.urlopen(f"{address}/regeneration", timeout=10) as response:
                if json.load(response)["step"] == "done":
                    break
            time.sleep(0.05)
        route.continue_()

    page.route(re.compile(re.escape(address)), hold_the_second)
    page.reload()
    expect(page.locator("summary")).to_have_count(7, timeout=20_000)
    show(page, "B")
    expect(page.get_by_label("Claim B-c1", exact=True)).to_have_value("New 1")
    expect(page.get_by_label("Title of B", exact=True)).to_be_enabled()


def test_the_new_tree_can_be_loaded_again_if_that_fails(page: Page, file: Path) -> None:
    show(page, "B")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Write topic B again with Claude").click()
    expect(page.locator("#state")).to_contain_text("Topic B is written again: ")
    address = f"{page.url}api/trees/{file.parent.name}"
    page.route(address, lambda route: route.abort())
    expect(page.locator("#message")).to_contain_text("does not answer", timeout=20_000)
    expect(page.locator("#tree")).to_be_hidden()  # it is the old one
    page.unroute(address)
    page.get_by_role("button", name="Load again").click()
    expect(page.get_by_label("Claim B-c1", exact=True)).to_have_value("New 1")
    expect(page.get_by_label("Title of B", exact=True)).to_be_enabled()
    expect(page.locator("#message")).to_be_empty()
    expect(page.get_by_role("button", name="Load again")).to_be_hidden()


@pytest.mark.parametrize("place", [{"page": 3}, {"seconds": 1.5}])
def test_a_source_that_is_not_lines_can_be_corrected(page: Page, file: Path, place: Json) -> None:
    tree = saved(file)
    tree["topics"][1]["claims"][0]["source"] = {"file": "talk", **place}
    file.write_text(json.dumps(tree), "utf-8")
    page.reload()
    expect(page.locator("#message")).to_contain_text("B-c1: its source must be lines of a file")
    show(page, "B")
    page.get_by_label("File of B-c1").fill("b/two.md")
    page.get_by_label("First line of B-c1").fill("2")
    page.get_by_label("Last line of B-c1").fill("4")
    save(page)
    expect(page.locator("#state")).to_have_text("Saved.")
    source = saved(file)["topics"][1]["claims"][0]["source"]
    assert source == {"file": "b/two.md", "first_line": 2, "last_line": 4}


@pytest.mark.parametrize("edited", [False, True])
def test_the_shares_are_proposed_anew_when_a_level_goes(
    page: Page, file: Path, edited: bool
) -> None:
    if edited:
        page.get_by_label("Points of level 1").fill("60")
        page.get_by_label("Points of level 2").fill("40")
    show(page, "A.1")
    page.get_by_role("button", name="Remove topic A.1").click()
    # There are still two levels.
    expect(page.get_by_label("Points of level 1")).to_have_value("60" if edited else "75")
    show(page, "A.2")
    page.get_by_role("button", name="Remove topic A.2").click()
    expect(page.get_by_label("Points of level 1")).to_have_value("100")
    expect(page.get_by_label("Points of level 2")).to_have_count(0)
    save(page)
    expect(page.locator("#state")).to_have_text("Saved.")
    assert saved(file)["level_shares"] == [100]


def test_the_shares_can_be_corrected_when_there_is_no_default(page: Page, file: Path) -> None:
    tree = saved(file)
    above = tree["topics"][1]
    for _ in range(5):  # B.1 and B.2, then two below B.1, and so on, down to level 6
        above["subtopics"] = [
            {
                "id": id_,
                "title": id_,
                "claims": [
                    {**claim, "id": f"{id_}-c{n}", "text": f"{id_} {n}"}
                    for n, claim in enumerate(above["claims"], start=1)
                ],
            }
            for id_ in (f"{above['id']}.1", f"{above['id']}.2")
        ]
        above = above["subtopics"][0]
    tree["level_shares"] = [40, 25, 15, 10, 6, 4]
    file.write_text(json.dumps(tree), "utf-8")
    page.reload()
    for id_ in ("B.1.1.1.1.1", "B.1.1.1.1.2"):
        show(page, id_)
        page.get_by_role("button", name=f"Remove topic {id_}").click()
    expect(page.get_by_label("Points of level 6")).to_have_count(0)
    expect(page.locator("#shares")).to_contain_text("Total 96, must be 100")
    save(page)
    expect(page.locator("#message")).to_contain_text("level_shares adds to 96, must be 100")
    page.get_by_label("Points of level 1").fill("44")
    save(page)
    expect(page.locator("#state")).to_have_text("Saved.")
    assert saved(file)["level_shares"] == [44, 25, 15, 10, 6]


def open_interview(page: Page) -> Locator:
    """The button that starts one, once the app can."""
    page.get_by_role("link", name="Interview").click()
    start = page.get_by_role("button", name="Start the interview")
    expect(start).to_be_enabled()
    return start


def test_the_pages_are_reached_by_links_and_keep_what_was_typed(page: Page) -> None:
    show(page, "B")
    title = page.get_by_label("Title of B", exact=True)
    title.fill("Changed")
    start = open_interview(page)
    expect(title).to_be_hidden()
    expect(page.get_by_role("link", name="Interview")).to_have_attribute("aria-current", "page")
    page.go_back()
    expect(title).to_have_value("Changed")
    expect(start).to_be_hidden()
    page.go_forward()
    expect(start).to_be_visible()
    page.on("dialog", lambda dialog: dialog.accept())  # the tree has a change that is not saved
    page.reload()
    expect(start).to_be_visible()


def set_reviewed(file: Path, reviewed: bool) -> None:
    file.write_text(json.dumps({**saved(file), "needs_review": not reviewed}), "utf-8")


@pytest.mark.parametrize(
    "writer",
    [
        FakeModelClient(
            {
                "interviewer": [
                    ["Hello. ", "What is a <b>hash</b> map?"],
                    ["Met\n", *[f"line {number}\n" for number in range(60)], "And why?"],
                ]
            }
        )
    ],
)
def test_an_interview_in_the_page(
    page: Page, file: Path, writer: FakeModelClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pieces = threading.Semaphore(0)  # that Claude may still send

    async def wait(self: FakeModelSession) -> None:
        while not pieces.acquire(blocking=False):
            await asyncio.sleep(0.01)

    monkeypatch.setattr(FakeModelSession, "_wait", wait)
    set_reviewed(file, False)
    start = open_interview(page)
    expect(page.locator("#begin")).to_contain_text("do not look at the content")
    start.click()
    expect(page.locator(".problem-note p")).to_contain_text("still to be looked over")
    set_reviewed(file, True)
    expect(start).to_be_enabled()
    start.click()
    expect(page.locator(".turn")).to_have_count(0)  # those of before are gone
    expect(start).to_be_hidden()
    question = page.locator(".claude p")
    state = page.locator("#chat-state")
    box = page.get_by_label("Your answer")
    send = page.get_by_role("button", name="Send")
    pieces.release()
    expect(question).to_have_text("Hello. ")
    expect(state).to_have_text("Claude is thinking…")
    box.fill("It is <i>quick</i>.")
    box.press("Enter")  # not before the question is complete
    pieces.release(2)
    expect(question).to_have_text("Hello. What is a <b>hash</b> map?")
    expect(state).to_have_text("About 30 minutes left.")
    expect(send).to_be_enabled()
    page.wait_for_timeout(100)  # the clock of Windows can take 16 ms to go on
    box.press("Shift+Enter")
    box.press_sequentially("Really")
    box.press("Enter")
    expect(page.locator(".you p")).to_have_text("It is <i>quick</i>.\nReally")
    expect(box).to_have_value("")
    expect(send).to_be_disabled()
    pieces.release(1000)
    expect(question.last).to_contain_text("And why?")
    turns = page.locator("#turns")
    left = turns.evaluate("box => box.scrollHeight - box.scrollTop - box.clientHeight")
    assert left < 2  # it follows what is said

    expect(send).to_be_enabled()
    finish = page.get_by_role("button", name="End the interview")
    page.once("dialog", lambda dialog: dialog.dismiss())
    finish.click()
    expect(send).to_be_enabled()  # it goes on
    page.once("dialog", lambda dialog: dialog.accept())
    finish.click()
    expect(page.locator(".note p")).to_contain_text("The interview is over. You ended it.")
    expect(start).to_be_enabled()
    expect(box).to_be_hidden()
    [transcript] = tmp_path.glob("ai-interviewer-data/interviews/*/transcript.jsonl")
    lines = transcript.read_text("utf-8").splitlines()
    answer = json.loads(lines[1])
    assert answer["text"] == "It is <i>quick</i>.\nReally"
    assert answer["started"] < answer["ended"]  # the app was told of the typing


class Failing(FakeModelClient):
    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        answer = super().next_answer(role, prompt)
        if answer == ["fail"]:
            raise ModelError("Claude did not answer: <b>overloaded</b>")
        return answer


@pytest.mark.parametrize(
    "writer", [Failing({"interviewer": [["Why?"], ["fail"], ["Met\nAnd how?"], ["no grade"] * 99]})]
)
def test_the_page_says_when_claude_fails_or_the_connection_is_lost(
    page: Page, file: Path, writer: Failing
) -> None:
    connections: list[WebSocketRoute] = []

    def pass_on(route: WebSocketRoute) -> None:
        route.connect_to_server()
        connections.append(route)

    set_reviewed(file, True)
    page.route_web_socket(re.compile("/ws$"), pass_on)
    page.reload()
    start = open_interview(page)
    connections[0].close()
    expect(page.locator("#status")).to_contain_text("Not connected")
    expect(start).to_be_disabled()
    expect(start).to_be_enabled()  # connected again
    expect(page.locator(".turn")).to_have_count(0)  # there was no interview, so nothing is lost

    start.click()
    question = page.locator(".claude p")
    expect(question).to_have_text("Why?")
    box = page.get_by_label("Your answer")
    box.fill("Because")
    # The question is there a moment before the app listens, and Enter does nothing until then.
    expect(page.get_by_role("button", name="Send")).to_be_enabled()
    box.press("Enter")
    note = page.locator(".problem-note p")
    expect(note).to_contain_text("Claude did not answer: <b>overloaded</b>")
    again = page.get_by_role("button", name="Try again")
    again.click()
    expect(question).to_have_text(["Why?", "And how?"])
    expect(again).to_be_hidden()

    connections[1].close()
    expect(note.last).to_contain_text("the interview is over. What was said until then is saved.")
    expect(start).to_be_enabled()
    expect(note).to_have_count(2)


REPORT = r"""# Results: \<b\>docs\</b\>

All that was said: [transcript.html](transcript.html)

|  | Score |
| --- | --- |
| **Mastery \| Score** | **37.50** |

- Given away: claim A-c1, in [turn 5](transcript.html#turn-5). `grading.json` has \*\*it\*\*.
- Second

```
=SUM(A:A)*2
```
"""


class Steps(dict[str, str]):
    """What the app does for each interview, by the name of its folder, as the test says it."""

    started: list[Path]  # the interviews that the app wanted to have graded


@pytest.fixture
def steps(monkeypatch: pytest.MonkeyPatch) -> Steps:
    """Nothing is graded. To be asked for before ``page``: the app takes ``start`` at its start."""
    steps = Steps()
    steps.started = []
    monkeypatch.setattr(Pipeline, "start", lambda _, folder: steps.started.append(folder))
    monkeypatch.setattr(Pipeline, "step", lambda _, name: steps.get(name))
    return steps


@pytest.mark.parametrize(
    "writer", [FakeModelClient({"interviewer": [["Why?"], ["Met\nAnd how?"], ["no grade"] * 99]})]
)
def test_a_new_report_is_shown_and_never_under_another_name(
    steps: Steps,
    page: Page,
    file: Path,
    writer: FakeModelClient,
    tmp_path: Path,
) -> None:
    results = page.locator("nav").get_by_role("link", name="Results")
    results.click()
    expect(page.locator("#no-interviews")).to_be_visible()
    set_reviewed(file, True)
    open_interview(page).click()
    expect(page.locator(".claude p")).to_have_text("Why?")
    page.once("dialog", lambda dialog: dialog.accept())
    [folder] = [found.parent for found in tmp_path.glob("*/interviews/*/interview.json")]
    steps[folder.name] = "grading"
    page.get_by_role("button", name="End the interview").click()
    note = page.locator(".note p")
    expect(note).to_contain_text("Claude grades it now, and its report opens here")
    note.get_by_role("link", name="Results").click()
    report = page.locator("#report")
    progress = page.locator("#grading")
    expect(progress).to_contain_text("Claude is giving the final grades")
    # By the stand-in: the app's own grading would write over the results that the test writes.
    assert [started.name for started in steps.started] == [folder.name]

    page.get_by_role("link", name="Interview").click()
    expect(report).to_be_hidden()
    (folder / "transcript.html").write_text("<p id='turn-5'>All of it</p>", "utf-8")
    write_results(folder, REPORT)
    steps[folder.name] = "regrading"  # so this report is not the last one
    page.wait_for_timeout(3500)  # longer than the page takes to look again
    expect(report).to_be_hidden()
    del steps[folder.name]
    expect(report).to_be_visible()  # it opens by itself
    expect(report.locator("h3")).to_have_text("Results: <b>docs</b>")
    expect(report.locator("th")).to_have_text(["", "Score"])
    expect(report.locator("td strong")).to_have_text(["Mastery | Score", "37.50"])
    expect(report.locator("li")).to_have_text(
        ["Given away: claim A-c1, in turn 5. grading.json has **it**.", "Second"]
    )
    expect(report.locator("pre")).to_have_text("=SUM(A:A)*2")
    with page.expect_popup() as opened:
        report.get_by_role("link", name="turn 5").click()
    expect(opened.value.locator("p")).to_have_text("All of it")
    assert opened.value.url.endswith("/transcript#turn-5")
    opened.value.close()

    page.get_by_role("link", name="Interview").click()
    page.wait_for_timeout(3500)  # longer than the page takes to look again
    expect(report).to_be_hidden()  # it opens only once
    results.click()
    (folder / "report.md").write_text("# Graded again", "utf-8")
    expect(report).to_have_text("Graded again")
    second = folder.with_name("2000-01-01-000000-old")
    second.mkdir()
    (second / "interview.json").write_text("{}", "utf-8")
    page.reload()
    expect(report).to_have_text("Graded again")  # the newest one
    page.locator("#interviews").select_option(second.name)
    expect(progress).to_contain_text(f'interviewer end "{second}"')
    expect(report).to_be_empty()

    write_results(second, "")
    (second / "report.md").write_bytes(b"\xff\xfe")
    page.locator("#interviews").select_option(folder.name)
    expect(report).to_have_text("Graded again")
    page.locator("#interviews").select_option(second.name)
    expect(page.locator("#results-message")).to_contain_text("cannot read")
    expect(report).to_be_empty()  # not the scores of the other interview
    page.locator("#interviews").select_option(folder.name)
    expect(report).to_have_text("Graded again")
    for gone in (folder, second):
        (gone / "interview.json").unlink()
    expect(page.locator("#no-interviews")).to_be_visible()
    expect(report).to_be_empty()


class Interviewing(Grader):
    """Asks two questions and grades the answer, but one call of the grader fails."""

    def __init__(self, fails_at: int) -> None:
        super().__init__()
        self.fails_at = fails_at

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        if role == "interviewer":
            return ["Met\nAnd how?"] if self.prompts else self._note(role, prompt, ["Why?"])
        if sum(asked == "grader" for asked, _ in self.prompts) == self.fails_at - 1:
            self._note(role, prompt, [])
            raise ModelError("Claude is <b>overloaded</b>")
        return super().next_answer(role, prompt)

    def _note(self, role: str, prompt: str, answer: list[str]) -> list[str]:
        self.prompts.append((role, prompt))
        return answer


@pytest.mark.parametrize(
    ("writer", "state", "action"),
    [
        (Interviewing(2), "Grading failed", "Go on with the grading"),
        # After three grades, the stated scores and the leak check it is the regrade that fails.
        (Interviewing(6), "The scores are provisional", "Try to complete them"),
    ],
)
def test_the_results_appear_by_themselves_and_a_failed_grading_can_be_resumed(
    page: Page,
    file: Path,
    writer: Interviewing,
    state: str,
    action: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provisional = "provisional" in state
    if provisional:
        reject_once(monkeypatch)
    set_reviewed(file, True)
    open_interview(page).click()
    expect(page.locator(".claude p")).to_have_text("Why?")
    box = page.get_by_label("Your answer")
    box.fill("It caches it.")
    # The question is there a moment before the app listens, and Enter does nothing until then.
    expect(page.get_by_role("button", name="Send")).to_be_enabled()
    box.press("Enter")
    expect(page.locator(".claude p").last).to_have_text("And how?")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="End the interview").click()

    progress = page.locator("#grading")
    expect(progress).to_contain_text(state)  # the page opens by itself
    expect(progress.locator(".problem")).to_have_text("Claude is <b>overloaded</b>")
    report = page.locator("#report")
    warning = report.get_by_text("These scores are PROVISIONAL")
    expect(warning).to_have_count(int(provisional))
    progress.get_by_role("button", name=action).click()
    expect(progress).to_be_empty()
    expect(report.locator("h4").first).to_have_text("Scores")
    expect(warning).to_have_count(0)


def test_rejected_grades_come_with_what_to_do_and_no_button(
    page: Page, tmp_path: Path, file: Path
) -> None:
    folder = tmp_path / "ai-interviewer-data" / "interviews" / "2026-01-01-000000-docs"
    folder.mkdir(parents=True)
    for name in ("interview.json", "end.json"):
        (folder / name).write_text("{}", "utf-8")
    write_results(folder, "# Results")
    (folder / "grading.json").write_text('{"ended": "1", "regraded": "1"}', "utf-8")
    scores = {"graded": "1", "provisional": True, "problems": [{"check": "quotes"}]}
    (folder / "scores.json").write_text(json.dumps(scores), "utf-8")
    page.locator("nav").get_by_role("link", name="Results").click()
    progress = page.locator("#grading")
    expect(progress.locator(".problem")).to_contain_text("made again once already")
    expect(progress.locator("pre")).to_have_text(str(folder))
    expect(progress.get_by_role("button")).to_have_count(0)
    (folder / "grading.json").unlink()
    expect(progress.get_by_role("button", name="Grade it now")).to_be_visible()


def open_settings(page: Page) -> Locator:
    page.get_by_role("link", name="Settings").click()
    topics = page.get_by_label("max_topics")
    expect(topics).to_be_visible()
    return topics


def origin(field: Locator) -> Locator:
    return field.locator("xpath=following-sibling::p")


def test_a_setting_is_changed_and_a_wrong_value_is_not(page: Page, tmp_path: Path) -> None:
    file = tmp_path / "interviewer.toml"
    topics = open_settings(page)
    button = page.get_by_role("button", name="Save settings")
    state = page.locator("#settings-state")
    expect(topics).to_have_value("60")
    expect(origin(topics)).to_have_text("Not changed. Default: 60. From 3 to 500.")
    expect(page.locator("#settings-file")).to_have_text(str(file))
    expect(page.locator("#waiting")).to_be_hidden()
    expect(button).to_be_disabled()

    topics.fill("2")
    expect(state).to_have_text("Not saved yet.")
    button.click()  # the browser says why not
    expect(topics).to_be_focused()
    topics.fill("40")
    folder = page.get_by_label("data_dir")
    before = folder.input_value()
    folder.fill("not a <b>full</b> path")
    button.click()
    message = page.locator("#settings-message")
    expect(message).to_contain_text("data_dir must be a full folder path")
    expect(message).to_contain_text("<b>")
    assert not file.exists()
    expect(topics).to_have_value("40")  # what was typed stays
    folder.fill(before)
    page.get_by_label("console_log_level").select_option("INFO")
    button.click()
    expect(state).to_have_text("Saved.")
    expect(message).to_be_empty()
    assert file.read_text("utf-8") == "console_log_level = 'INFO'\nmax_topics = 40\n"
    expect(origin(topics)).to_have_text("Set in the file. Default: 60. From 3 to 500.")
    expect(page.locator("#waiting")).to_contain_text("old value of console_log_level, max_topics.")
    expect(button).to_be_disabled()

    topics.fill("50")
    page.get_by_role("button", name="Discard changes").last.click()
    expect(topics).to_have_value("40")
    expect(state).to_be_empty()


def test_a_setting_of_the_environment_is_shown_as_such_and_a_broken_file_is_explained(
    page: Page, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INTERVIEWER_MAX_TOPICS", "20")
    page.reload()
    topics = open_settings(page)
    expect(topics).to_have_value("20")
    expect(topics).to_be_disabled()
    expect(origin(topics)).to_contain_text("the environment variable INTERVIEWER_MAX_TOPICS")

    (tmp_path / "interviewer.toml").write_text("port = ", "utf-8")
    again = page.get_by_role("button", name="Load again").last
    again.click()
    expect(page.locator("#settings-message")).to_contain_text("is not valid TOML")
    (tmp_path / "interviewer.toml").write_text("port = 9000", "utf-8")
    again.click()
    expect(page.get_by_label("port", exact=True)).to_have_value("9000")
    expect(page.locator("#settings-message")).to_be_empty()


@pytest.mark.parametrize("fixed", [False, True])
def test_a_folder_that_was_not_edited_stays_exactly_as_it_is(
    page: Page, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fixed: bool
) -> None:
    file = tmp_path / "interviewer.toml"
    # A no-break space: a page that trims would drop it, and Windows allows it at the end of a
    # folder's name, unlike a plain space.
    folder = str(tmp_path / "ends in a space\u00a0")
    before = "" if fixed else f"data_dir = '{folder}'\n"
    file.write_text(before, "utf-8")
    if fixed:
        monkeypatch.setenv("INTERVIEWER_DATA_DIR", folder)
    page.reload()
    topics = open_settings(page)
    state = page.locator("#settings-state")
    expect(page.get_by_label("data_dir")).to_have_value(folder)
    expect(page.get_by_role("button", name="Save settings")).to_be_disabled()
    topics.fill("40")
    page.get_by_role("button", name="Save settings").click()
    expect(state).to_have_text("Saved.")
    assert file.read_text("utf-8") == before + "max_topics = 40\n"
    if not fixed:
        page.get_by_label("data_dir").fill(folder + "\u00a0")
        page.get_by_role("button", name="Save settings").click()
        expect(state).to_have_text("Saved.")
        changed = tomllib.loads(file.read_text("utf-8"))
        assert changed == {"data_dir": folder + "\u00a0", "max_topics": 40}
        assert Path(folder + "\u00a0").is_dir()


# A microphone that is silent until the test says `speak(true)`.
FAKE_MICROPHONE = """
navigator.mediaDevices.getUserMedia = async () => {
  const context = new AudioContext();
  const voice = new GainNode(context, { gain: 0 });
  const end = new MediaStreamAudioDestinationNode(context);
  const tone = new OscillatorNode(context);
  tone.connect(voice).connect(end);
  tone.start();
  window.speak = (on) => { voice.gain.value = on ? 1 : 0; };
  window.unplug = () => end.stream.getTracks()[0].dispatchEvent(new Event("ended"));
  return end.stream;
};
"""


class Whisper:
    """Hears what the test says."""

    words = "a cash"
    complete = True
    talking = False  # the last sound that the app got was no silence

    broken = False  # the voice detection

    def chance(self, frame: bytes) -> float:
        if self.broken:
            raise RuntimeError("ONNX")
        self.talking = any(frame)
        return float(self.talking)

    def __init__(self) -> None:
        self.may_answer = threading.Event()
        self.may_answer.set()
        self.waits = threading.Event()

    def hear(self, sound: bytes, terms: str) -> Heard:
        heard = Heard(self.words, self.complete)
        if not self.may_answer.is_set():
            self.waits.set()
            self.may_answer.wait(30)
        return heard


@pytest.fixture
def whisper(monkeypatch: pytest.MonkeyPatch) -> Whisper:
    """To be asked for before ``page``. Only the keys end an answer, so no test depends on time."""
    whisper = Whisper()
    monkeypatch.setenv("INTERVIEWER_TURN_PAUSE_MS", "20000")
    monkeypatch.setattr(turns, "MAYBE_DONE", 20)  # nothing is prepared
    monkeypatch.setattr(microphone, "load_speech", lambda: Recognizer(whisper.hear))
    monkeypatch.setattr(microphone, "load_vad", lambda: lambda: whisper.chance)
    return whisper


def begin_to_speak(page: Page, file: Path) -> None:
    """Begin an interview, and press the button of the microphone."""
    set_reviewed(file, True)
    page.add_init_script(FAKE_MICROPHONE)
    page.reload()
    open_interview(page).click()
    expect(page.locator(".claude p")).to_have_text("Why?")
    expect(page.get_by_role("button", name="Send", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Turn on the microphone").click()


def listen(page: Page, file: Path) -> Locator:
    """The same, until it is on. Gives the line that shows what is heard."""
    begin_to_speak(page, file)
    line = page.locator("#hearing")
    expect(line).to_have_text("The microphone is on. Just speak.")
    return line


def speak(page: Page, whisper: Whisper, on: bool) -> None:
    """Returns when the app has heard it, so that no sound is left that comes after a key."""
    page.evaluate("on => speak(on)", on)
    give_up = time.monotonic() + 20
    while whisper.talking != on:
        assert time.monotonic() < give_up
        page.wait_for_timeout(20)


ANSWERED = ["Met\nAnd how?"], ["Met\nAnd when?"], ["Met\nAnd who?"]


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_an_answer_is_spoken_corrected_and_sent(
    whisper: Whisper, steps: Steps, page: Page, file: Path
) -> None:
    line = listen(page, file)
    box = page.get_by_label("Your answer")
    said = page.locator(".you p")
    expect(box).to_be_focused()
    speak(page, whisper, True)
    expect(line).to_have_text("Hearing you: a cash")
    speak(page, whisper, False)
    page.keyboard.down("Control")
    expect(line).to_have_text("Held open: a cash")
    page.keyboard.up("Control")
    expect(line).to_have_text("Hearing you: a cash")
    expect(box).to_have_value("")
    page.keyboard.press("Escape")
    expect(box).to_have_value("a cash")
    expect(line).to_have_text("The microphone is on. Just speak.")
    expect(said).to_have_count(0)  # not before the user sends it

    box.press("Backspace")
    box.press_sequentially("che")
    whisper.words = "is fast"  # what is said now comes after what is there
    speak(page, whisper, True)
    expect(line).to_have_text("Hearing you: is fast")
    speak(page, whisper, False)
    box.press("Enter")  # ends and sends it
    expect(said).to_have_text("a casche is fast")
    expect(box).to_have_value("")

    expect(page.locator(".claude p").last).to_have_text("And how?")
    expect(page.get_by_role("button", name="Send", exact=True)).to_be_enabled()
    page.get_by_label("Send what I say as soon as I stop").check()
    whisper.words = "by itself"
    speak(page, whisper, True)
    expect(line).to_have_text("Hearing you: by itself")
    speak(page, whisper, False)
    page.keyboard.press("Escape")
    expect(said.last).to_have_text("by itself")

    expect(page.locator(".claude p").last).to_have_text("And when?")
    expect(page.get_by_role("button", name="Send", exact=True)).to_be_enabled()
    whisper.complete = False
    speak(page, whisper, True)
    expect(line).to_contain_text("Hearing you")
    speak(page, whisper, False)
    page.keyboard.press("Escape")
    expect(line).to_contain_text("can be missing")
    expect(box).to_have_value("by itself")
    expect(said).to_have_count(2)  # so it is not sent by itself


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"]]})])
def test_the_microphone_ends_with_the_interview_or_when_it_is_lost(
    whisper: Whisper, steps: Steps, page: Page, file: Path
) -> None:
    line = listen(page, file)
    page.get_by_label("Send what I say as soon as I stop").check()
    speak(page, whisper, True)
    expect(line).to_have_text("Hearing you: a cash")
    page.evaluate("unplug()")  # before the user was done, so it is not sent by itself
    expect(page.locator(".problem-note p")).to_contain_text("lost the microphone")
    expect(page.get_by_label("Your answer")).to_have_value("a cash")  # what was said is kept
    expect(line).to_be_hidden()
    page.get_by_role("button", name="Turn on the microphone").click()
    expect(line).to_have_text("The microphone is on. Just speak.")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="End the interview").click()
    expect(page.locator(".note p")).to_contain_text("The interview is over.")
    expect(
        page.get_by_role("button", name="Turn on the microphone", include_hidden=True)
    ).to_have_count(1)


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"]]})])
def test_the_page_says_why_there_is_no_microphone(
    whisper: Whisper, steps: Steps, page: Page, file: Path
) -> None:
    listen(page, file)
    button = page.get_by_role("button", name="Turn off the microphone")
    button.click()
    page.evaluate(
        "navigator.mediaDevices.getUserMedia = async () => { throw new Error('denied'); }; 0"
    )
    page.get_by_role("button", name="Turn on the microphone").click()
    expect(page.locator(".problem-note p")).to_contain_text("the microphone: denied")
    expect(page.get_by_role("button", name="Turn on the microphone")).to_be_enabled()


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_an_answer_waits_for_what_is_said_before_its_first_part_is_text(
    whisper: Whisper,
    steps: Steps,
    page: Page,
    file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(speech, "LIMIT", 60.0)  # Whisper is as slow as the test wants
    line = listen(page, file)
    page.get_by_label("Send what I say as soon as I stop").check()
    speak(page, whisper, True)
    expect(line).to_have_text("Hearing you: a cash")
    whisper.words = "a cache"  # so the first part still changes, once the second has begun
    whisper.may_answer.clear()
    while not whisper.waits.is_set():
        page.wait_for_timeout(20)
    speak(page, whisper, False)
    page.keyboard.press("Escape")
    speak(page, whisper, True)
    expect(line).to_have_text("Hearing you: …")  # the second part, without text so far
    whisper.may_answer.set()
    box = page.get_by_label("Your answer")
    expect(box).to_have_value("a cache")
    expect(line).to_contain_text("Hearing you")
    said = page.locator(".you p")
    expect(said).to_have_count(0)  # the user still speaks
    speak(page, whisper, False)
    page.keyboard.press("Escape")
    expect(said).to_have_text("a cache a cache")
    expect(box).to_have_value("")


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_the_interview_goes_on_by_typing_when_the_voice_detection_fails(
    whisper: Whisper, steps: Steps, page: Page, file: Path
) -> None:
    line = listen(page, file)
    page.get_by_label("Send what I say as soon as I stop").check()
    speak(page, whisper, True)
    expect(line).to_have_text("Hearing you: a cash")
    whisper.broken = True  # while the user speaks, who wants it sent by itself
    problem = page.locator(".problem-note p")
    expect(problem).to_contain_text("The microphone is off: the speech models failed.")
    box = page.get_by_label("Your answer")
    expect(box).to_have_value("a cash")  # what was said until then
    expect(line).to_contain_text("can be missing")
    expect(page.locator(".you p")).to_have_count(0)  # but the user was not done
    box.fill("typed")
    box.press("Enter")
    expect(page.locator(".you p")).to_have_text("typed")
    expect(page.locator(".claude p").last).to_have_text("And how?")


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_the_interview_goes_on_by_typing_when_the_microphone_cannot_start(
    whisper: Whisper, steps: Steps, page: Page, file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise RuntimeError("no model")

    monkeypatch.setattr(microphone, "load_vad", broken)
    begin_to_speak(page, file)
    problem = page.locator(".problem-note p")
    expect(problem).to_contain_text("The microphone is off: the speech models failed.")
    button = page.get_by_role("button", name="Turn on the microphone")
    expect(button).to_be_enabled()

    # The browser gives the microphone, but then cannot take its sound.
    page.evaluate(
        """() => {
          const open = navigator.mediaDevices.getUserMedia;
          navigator.mediaDevices.getUserMedia = async () => (window.given = await open());
          const Real = AudioContext;
          window.AudioContext = function (options) {
            if (options) throw new Error("no sound here");
            return new Real();
          };
        }"""
    )
    button.click()
    expect(problem.last).to_contain_text("no sound here")
    assert page.evaluate("given.getTracks().map((track) => track.readyState)") == ["ended"]
    box = page.get_by_label("Your answer")
    box.fill("typed")
    box.press("Enter")
    expect(page.locator(".claude p").last).to_have_text("And how?")


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_what_arrives_after_the_microphone_is_off_is_not_sent_by_itself(
    whisper: Whisper, steps: Steps, page: Page, file: Path
) -> None:
    connections: list[WebSocketRoute] = []

    def pass_on(route: WebSocketRoute) -> None:
        route.connect_to_server()
        connections.append(route)

    page.route_web_socket(re.compile("/ws$"), pass_on)
    line = listen(page, file)
    page.get_by_label("Send what I say as soon as I stop").check()
    page.get_by_role("button", name="Turn off the microphone").click()
    # The app had the sound before that, but its messages about it come only now.
    late = {"type": "heard", "turn": 1, "text": "", "final": False, "complete": True}
    connections[-1].send(json.dumps(late))
    expect(line).to_have_text("Hearing you: …")
    connections[-1].send(json.dumps({**late, "text": "half an answer", "final": True}))
    expect(page.get_by_label("Your answer")).to_have_value("half an answer")
    expect(page.locator(".you p")).to_have_count(0)


@pytest.fixture
def spoken(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the voice said. Each sentence takes a minute, or no time at all if it is "Bye?"."""
    spoken: list[str] = []

    def speak(sentence: str) -> tuple[bytes, int]:
        spoken.append(sentence)
        return bytes(2 * 8000 * (0 if sentence == "Bye?" else 60) + 2), 8000

    monkeypatch.setattr(server, "load_voice", lambda folder: speak)
    return spoken


# How many sounds were stopped.
COUNT_SOUNDS = """() => {
    window.stopped = 0;
    const stop = AudioBufferSourceNode.prototype.stop;
    const all = new Set();
    AudioBufferSourceNode.prototype.stop = function () {
        all.add(this);
        window.stopped = all.size;
        stop.apply(this);
    };
}"""


def logged(tmp_path: Path, event: str) -> list[Json]:
    [log] = tmp_path.glob("ai-interviewer-data/**/*.log")
    lines = log.read_text("utf-8").splitlines()
    return [entry for entry in map(json.loads, lines) if entry["event"] == event]


def until_said(page: Page, spoken: list[str], *sentences: str) -> None:
    give_up = time.monotonic() + 20
    while spoken != list(sentences):
        assert time.monotonic() < give_up, spoken
        page.wait_for_timeout(20)


@pytest.mark.parametrize(
    "writer", [FakeModelClient({"interviewer": [["Hello. ", "Why?"], ["Met\nBye?"], *ANSWERED]})]
)
def test_the_questions_are_spoken_until_the_user_answers(
    spoken: list[str], steps: Steps, page: Page, file: Path, writer: FakeModelClient
) -> None:
    set_reviewed(file, True)
    start = open_interview(page)
    box = page.get_by_label("Speak the questions aloud")
    line = page.locator("#voice-state")
    expect(box).not_to_be_checked()
    expect(line).to_have_text("")
    box.check()
    expect(line).to_have_text("The voice is on.")
    page.reload()
    expect(box).to_be_checked()  # the browser remembers it
    expect(line).to_have_text("The voice is on.")
    start.click()
    answer = page.get_by_label("Your answer")
    send = page.get_by_role("button", name="Send", exact=True)
    expect(line).to_have_text("Speaking…")
    expect(send).to_be_enabled()  # the user can answer before it is done
    until_said(page, spoken, "Hello.", "Why?")
    answer.fill("It is quick.")
    answer.press("Enter")
    expect(page.locator(".claude p").last).to_have_text("Bye?")
    until_said(page, spoken, "Hello.", "Why?", "Bye?")
    expect(line).to_have_text("The voice is on.")  # it was stopped, and "Bye?" is over
    expect(send).to_be_enabled()
    answer.fill("Really.")
    answer.press("Enter")
    expect(line).to_have_text("Speaking…")
    box.uncheck()
    expect(line).to_have_text("")
    page.reload()
    expect(box).not_to_be_checked()


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_speaking_over_the_voice_stops_it_and_is_the_answer(
    whisper: Whisper, spoken: list[str], steps: Steps, page: Page, file: Path, tmp_path: Path
) -> None:
    page.get_by_role("link", name="Interview").click()
    page.get_by_label("Speak the questions aloud").check()
    hearing = listen(page, file)
    expect(page.locator("#voice-state")).to_have_text("Speaking…")
    page.get_by_label("Send what I say as soon as I stop").check()
    page.evaluate(COUNT_SOUNDS)
    speak(page, whisper, True)
    expect(page.locator("#voice-state")).to_have_text("The voice is on.")
    page.wait_for_function("window.stopped === 1")
    expect(page.locator(".claude h3")).to_have_text("Interviewer (interrupted)")
    expect(hearing).to_have_text("Hearing you: a cash")
    speak(page, whisper, False)
    page.keyboard.press("Escape")
    expect(page.locator(".you p")).to_have_text("a cash")  # sent by itself
    expect(page.locator(".claude p").last).to_have_text("And how?")
    [transcript] = tmp_path.glob("ai-interviewer-data/interviews/*/transcript.jsonl")
    question, answer = map(json.loads, transcript.read_text("utf-8").splitlines()[:2])
    assert question["text"] == "Why?" and question["interrupted_at"] is None
    assert answer["previous_cut_at"] == 0  # of one word that takes a minute
    [noticed], [silent] = logged(tmp_path, "bargein.detected"), logged(tmp_path, "bargein.silent")
    assert noticed["by"] == "speech" and noticed["speech"] > 0.1
    assert silent["seconds"] >= 0 and not silent["stops_claude"]


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_spoken_controls_act_at_once_and_are_no_text_in_the_box(
    whisper: Whisper,
    spoken: list[str],
    steps: Steps,
    page: Page,
    file: Path,
    writer: FakeModelClient,
    tmp_path: Path,
) -> None:
    def say(words: str) -> None:
        whisper.words = words
        speak(page, whisper, True)
        expect(hearing).to_have_text(f"Hearing you: {words}")
        speak(page, whisper, False)
        page.keyboard.press("Escape")
        expect(hearing).to_have_text("The microphone is on. Just speak.")

    page.get_by_role("link", name="Interview").click()
    page.get_by_label("Speak the questions aloud").check()
    hearing = listen(page, file)
    voice, state = page.locator("#voice-state"), page.locator("#chat-state")
    box, said = page.get_by_label("Your answer"), page.locator(".you p")
    page.get_by_label("Send what I say as soon as I stop").check()
    expect(voice).to_have_text("Speaking…")

    say("Repeat that.")
    until_said(page, spoken, "Why?", "Why?")
    expect(voice).to_have_text("Speaking…")
    say("Wait.")
    expect(voice).to_have_text("The voice is on.")
    expect(state).to_contain_text("The interviewer waits for your answer.")
    expect(box).to_have_value("")
    expect(said).to_have_count(0)
    assert len(writer.prompts) == 1  # no call to Claude for these two

    box.fill("It is")
    say("Skip.")  # what was written is not thrown away
    expect(box).to_have_value("It is Skip.")
    box.fill("")
    say("Skip that.")
    expect(said).to_have_text(["Skip that."])
    expect(page.locator(".claude p").last).to_have_text("And how?")
    expect(state).not_to_contain_text("waits")
    page.get_by_label("Send what I say as soon as I stop").uncheck()
    expect(page.get_by_role("button", name="Send", exact=True)).to_be_enabled()
    say("Can you rephrase?")
    expect(said).to_have_text(["Skip that.", "Can you rephrase?"])
    controls = [entry["control"] for entry in logged(tmp_path, "control.spoken")]
    assert controls == ["repeat", "wait", "skip", "rephrase"]


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_the_next_question_is_prepared_while_the_user_is_silent(
    whisper: Whisper,
    steps: Steps,
    page: Page,
    file: Path,
    writer: FakeModelClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hearing = listen(page, file)
    monkeypatch.setattr(turns, "MAYBE_DONE", 0.5)
    box = page.get_by_label("Your answer")
    box.fill("It is ")
    speak(page, whisper, True)
    expect(hearing).to_have_text("Hearing you: a cash")
    speak(page, whisper, False)
    give_up = time.monotonic() + 20
    while not logged(tmp_path, "speculate.prepared"):
        assert time.monotonic() < give_up
        page.wait_for_timeout(20)
    expect(page.locator(".claude p")).to_have_text(["Why?"])  # the user is not done
    box.press("Enter")
    expect(page.locator(".you p")).to_have_text(["It is a cash"])
    expect(page.locator(".claude p")).to_have_text(["Why?", "And how?"])
    assert len(writer.prompts) == 2
    assert len(logged(tmp_path, "speculate.hit")) == 1


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_typing_stops_the_voice(
    spoken: list[str], steps: Steps, page: Page, file: Path, tmp_path: Path
) -> None:
    set_reviewed(file, True)
    start = open_interview(page)
    page.get_by_label("Speak the questions aloud").check()
    line = page.locator("#voice-state")
    expect(line).to_have_text("The voice is on.")
    start.click()
    expect(line).to_have_text("Speaking…")
    page.get_by_label("Your answer").press_sequentially("It")
    expect(line).to_have_text("The voice is on.")
    expect(page.locator(".claude h3")).to_have_text("Interviewer (interrupted)")
    [noticed] = logged(tmp_path, "bargein.detected")  # only the first letter
    assert noticed["by"] == "typing"


LONG = ["Met\nRight. ", *["And "] * 99]


class Waiting(FakeModelClient):
    """Its second answer stops after the first sentence, until it is interrupted."""

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        self.delay = 0.3 if len(self.prompts) == 1 else 0
        return super().next_answer(role, prompt)


@pytest.mark.parametrize(
    "writer",
    [Waiting({"interviewer": [["Why?"], LONG, ["Met\nAnd how?"]]})],
)
def test_speaking_into_what_claude_is_writing_stops_it_and_adds_to_the_answer(
    whisper: Whisper, spoken: list[str], steps: Steps, page: Page, file: Path, writer: Waiting
) -> None:
    page.get_by_role("link", name="Interview").click()
    page.get_by_label("Speak the questions aloud").check()
    hearing = listen(page, file)
    page.get_by_label("Send what I say as soon as I stop").check()
    box = page.get_by_label("Your answer")
    box.fill("It is quick.")
    box.press("Enter")
    until_said(page, spoken, "Why?", "Right.")
    expect(page.locator("#voice-state")).to_have_text("Speaking…")
    speak(page, whisper, True)
    expect(hearing).to_have_text("Hearing you: a cash")
    expect(page.get_by_role("button", name="Send", exact=True)).to_be_enabled()
    speak(page, whisper, False)
    page.keyboard.press("Escape")
    expect(page.locator(".you p").last).to_have_text("a cash")
    expect(page.locator(".claude p").last).to_have_text("And how?")
    cut = "Interviewer (interrupted)"
    expect(page.locator(".claude h3")).to_have_text([cut, cut, "Interviewer"])
    assert "It is quick.\na cash\n" in writer.prompts[-1][1]


class Held:
    """The connection of the page, where messages of the app can be held back."""

    def __init__(self, page: Page) -> None:
        self.what = ""  # those that have this in them are held back
        self.messages: list[str] = []
        page.route_web_socket(re.compile("/ws$"), self._connect)

    def _connect(self, route: WebSocketRoute) -> None:
        self.route = route
        route.connect_to_server().on_message(self._pass_on)

    def _pass_on(self, message: str | bytes) -> None:
        assert isinstance(message, str)
        if self.what and self.what in message:
            self.messages.append(message)
        else:
            self.route.send(message)

    def wait(self, page: Page) -> None:
        give_up = time.monotonic() + 20
        while not self.messages:
            assert time.monotonic() < give_up
            page.wait_for_timeout(20)

    def let_go(self) -> None:
        self.what = ""
        messages, self.messages = self.messages, []
        for message in messages:
            self.route.send(message)


@pytest.mark.parametrize(
    ("corrected", "writer"),
    [
        (corrected, Waiting({"interviewer": [["Why?"], LONG, ["Met\nAnd how?"]]}))
        for corrected in (False, True)
    ],
)
def test_a_short_interruption_is_sent_once_the_app_is_ready_for_it(
    whisper: Whisper,
    spoken: list[str],
    steps: Steps,
    page: Page,
    file: Path,
    writer: Waiting,
    corrected: bool,
) -> None:
    held = Held(page)
    page.get_by_role("link", name="Interview").click()
    page.get_by_label("Speak the questions aloud").check()
    hearing = listen(page, file)
    page.get_by_label("Send what I say as soon as I stop").check()
    box = page.get_by_label("Your answer")
    box.fill("It is quick.")
    box.press("Enter")
    until_said(page, spoken, "Why?", "Right.")
    expect(page.locator("#voice-state")).to_have_text("Speaking…")
    held.what = '"state":"listening"'
    speak(page, whisper, True)
    expect(hearing).to_have_text("Hearing you: a cash")
    held.wait(page)  # as if Claude took longer to stop
    speak(page, whisper, False)
    page.keyboard.press("Escape")
    expect(box).to_have_value("a cash")
    said = page.locator(".you p")
    expect(said).to_have_count(1)
    if corrected:
        box.press_sequentially("e")
    held.let_go()
    if corrected:  # then the user sends it
        expect(page.get_by_role("button", name="Send", exact=True)).to_be_enabled()
        expect(said).to_have_count(1)
    else:
        expect(said.last).to_have_text("a cash")
        expect(page.locator(".claude p").last).to_have_text("And how?")


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_sound_that_arrives_after_the_user_broke_in_is_not_played(
    spoken: list[str], steps: Steps, page: Page, file: Path
) -> None:
    held = Held(page)
    set_reviewed(file, True)
    page.reload()
    start = open_interview(page)
    page.get_by_label("Speak the questions aloud").check()
    line = page.locator("#voice-state")
    expect(line).to_have_text("The voice is on.")
    page.evaluate("""() => {
        window.started = 0;
        const start = AudioBufferSourceNode.prototype.start;
        AudioBufferSourceNode.prototype.start = function (...from) {
            window.started++;
            start.apply(this, from);
        };
    }""")
    start.click()
    page.wait_for_function("window.started === 1")
    held.what = '"interrupt"'
    box = page.get_by_label("Your answer")
    box.press_sequentially("It")
    held.wait(page)  # the page does not know yet that the app has stopped
    held.route.send(json.dumps({"type": "audio", "rate": 8000, "pcm": "AAAA" * 8000}))
    held.route.send(json.dumps({"type": "note", "message": "after it", "interview": None}))
    expect(page.locator(".note p")).to_have_text("after it")
    assert page.evaluate("started") == 1
    expect(line).to_have_text("The voice is on.")
    held.let_go()
    box.press("Enter")
    page.wait_for_function("window.started === 2")  # the next question
    expect(line).to_have_text("Speaking…")


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Why?"], *ANSWERED]})])
def test_enter_sends_what_was_said_while_the_voice_speaks(
    whisper: Whisper, spoken: list[str], steps: Steps, page: Page, file: Path
) -> None:
    page.get_by_role("link", name="Interview").click()
    page.get_by_label("Speak the questions aloud").check()
    hearing = listen(page, file)
    expect(page.locator("#voice-state")).to_have_text("Speaking…")
    speak(page, whisper, True)
    expect(hearing).to_have_text("Hearing you: a cash")
    speak(page, whisper, False)
    page.get_by_label("Your answer").press("Enter")
    expect(page.locator(".you p")).to_have_text("a cash")
    until_said(page, spoken, "Why?", "And how?")


@pytest.mark.parametrize("writer", [FakeModelClient({"interviewer": [["Bye? ", "Why?"]]})])
def test_waiting_for_the_sound_is_no_silence(
    steps: Steps,
    page: Page,
    file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    may_speak = {"Bye?": threading.Event(), "Why?": threading.Event()}
    playing = threading.Semaphore(0)  # the silence began again

    def speak_slowly(sentence: str) -> tuple[bytes, int]:
        assert may_speak[sentence].wait(30)
        return bytes(2), 8000

    def waits_on() -> None:
        """The page tells the app to wait on, as it does every 5 seconds."""
        while playing.acquire(blocking=False):
            pass
        page.clock.run_for(6000)
        assert playing.acquire(timeout=20)

    monkeypatch.setattr(server, "load_voice", lambda folder: speak_slowly)
    monkeypatch.setattr(LiveInterview, "playing", lambda *_: playing.release())
    set_reviewed(file, True)
    page.clock.install()
    page.reload()
    start = open_interview(page)
    line = page.locator("#voice-state")
    page.get_by_label("Speak the questions aloud").check()
    expect(line).to_have_text("The voice is on.")
    # How many sounds were played to their end.
    page.evaluate("""() => {
        window.played = 0;
        const start = AudioBufferSourceNode.prototype.start;
        AudioBufferSourceNode.prototype.start = function (...from) {
            this.addEventListener("ended", () => window.played++);
            start.apply(this, from);
        };
    }""")
    start.click()
    send = page.get_by_role("button", name="Send", exact=True)
    expect(send).to_be_enabled()
    expect(line).to_have_text("Speaking…")  # before the first sound
    waits_on()
    may_speak["Bye?"].set()
    page.wait_for_function("window.played === 1")
    expect(line).to_have_text("Speaking…")  # between two
    waits_on()

    while playing.acquire(blocking=False):
        pass
    may_speak["Why?"].set()
    expect(line).to_have_text("The voice is on.")
    assert playing.acquire(timeout=20)  # the time to think begins now


@pytest.mark.parametrize(
    ("broken", "why", "writer"),
    [
        (
            "window.AudioContext = class { constructor() { throw new Error('no device'); } };",
            "no",
            FakeModelClient({"interviewer": [["Why?"], *ANSWERED]}),
        ),
        (
            "AudioBufferSourceNode.prototype.start = () => { throw new Error('no start'); };",
            "no",
            FakeModelClient({"interviewer": [["Why?"], *ANSWERED]}),
        ),
        # It waits for ever, as without a loudspeaker.
        (
            "Object.defineProperty(AudioContext.prototype, 'currentTime', { value: 0 });",
            "it does",
            FakeModelClient({"interviewer": [["Why?"], *ANSWERED]}),
        ),
    ],
)
def test_the_interview_goes_on_when_the_browser_cannot_play_the_voice(
    spoken: list[str], steps: Steps, page: Page, file: Path, broken: str, why: str
) -> None:
    set_reviewed(file, True)
    page.clock.install()
    page.add_init_script(broken)
    page.reload()
    start = open_interview(page)
    box = page.get_by_label("Speak the questions aloud")
    box.check()
    expect(page.locator("#voice-state")).to_have_text("The voice is on.")
    start.click()
    until_said(page, spoken, "Why?")
    problem = page.locator(".problem-note p")
    if why == "it does":
        expect(page.locator("#voice-state")).to_have_text("Speaking…")
        give_up = time.monotonic() + 20
        while not problem.count():  # the sound can still be on its way to the page
            assert time.monotonic() < give_up
            page.clock.run_for(6000)
    expect(problem).to_contain_text(f"The voice is off: the browser cannot play its sound: {why}")
    expect(box).not_to_be_checked()
    expect(page.locator("#voice-state")).to_have_text("")
    expect(page.get_by_role("button", name="Send", exact=True)).to_be_enabled()
    page.get_by_label("Your answer").fill("It is quick.")
    page.get_by_label("Your answer").press("Enter")
    expect(page.locator(".claude p").last).to_have_text("And how?")
    assert spoken == ["Why?"]


def test_the_page_says_why_there_is_no_voice(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(folder: Path) -> None:
        raise VoiceError("no download")

    monkeypatch.setattr(server, "load_voice", fail)
    open_interview(page)
    box = page.get_by_label("Speak the questions aloud")
    box.click()
    expect(page.locator(".problem-note p")).to_have_text("The voice is off: no download")
    expect(box).not_to_be_checked()
    expect(page.locator("#voice-state")).to_have_text("")
