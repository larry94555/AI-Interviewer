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
from test_regenerate import Writer, below, content_dir, workspace  # noqa: F401 (fixtures)
from test_tree_edit import Json

from interviewer.model import ModelError
from interviewer.server import HOST, new_server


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


def open_chat(page: Page) -> Locator:
    """The box to type in, once the app can take a message."""
    page.get_by_role("link", name="Chat").click()
    expect(page.locator("#status")).to_contain_text("Connected")
    return page.get_by_label("Your message")


def test_the_pages_are_reached_by_links_and_keep_what_was_typed(page: Page) -> None:
    show(page, "B")
    title = page.get_by_label("Title of B", exact=True)
    title.fill("Changed")
    open_chat(page).fill("A draft")
    expect(title).to_be_hidden()
    expect(page.get_by_role("link", name="Chat")).to_have_attribute("aria-current", "page")
    page.go_back()
    expect(title).to_have_value("Changed")
    expect(page.get_by_label("Your message")).to_be_hidden()
    page.go_forward()
    expect(page.get_by_label("Your message")).to_have_value("A draft")
    page.on("dialog", lambda dialog: dialog.accept())  # the tree has a change that is not saved
    page.reload()
    expect(page.get_by_label("Your message")).to_be_visible()


@pytest.mark.parametrize(
    "writer",
    [
        FakeModelClient(
            {
                "interviewer": [
                    ["A <b>hash", "</b> map"],
                    ["Second"],
                    [f"line {number}\n" for number in range(60)],
                ]
            }
        )
    ],
)
def test_an_answer_of_claude_streams_into_the_chat(
    page: Page, writer: FakeModelClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    pieces = threading.Semaphore(0)  # that Claude may still send

    async def wait(self: FakeModelSession) -> None:
        while not pieces.acquire(blocking=False):
            await asyncio.sleep(0.01)

    monkeypatch.setattr(FakeModelSession, "_wait", wait)
    box = open_chat(page)
    send = page.get_by_role("button", name="Send")
    box.press("Enter")  # nothing to send
    expect(page.locator(".turn")).to_have_count(0)
    box.fill("What is <i>this</i>?")
    box.press("Shift+Enter")
    box.press_sequentially("Tell me")
    box.press("Enter")
    expect(page.locator(".you p")).to_have_text("What is <i>this</i>?\nTell me")
    expect(box).to_have_value("")
    answer = page.locator(".claude p")
    pieces.release()
    expect(answer).to_have_text("A <b>hash")
    expect(page.locator("#chat-state")).to_have_text("Claude is answering…")
    expect(send).to_be_disabled()
    box.fill("Next")
    box.press("Enter")  # not before the answer is complete
    pieces.release(1000)
    expect(answer).to_have_text("A <b>hash</b> map")
    expect(send).to_be_enabled()
    expect(box).to_have_value("Next")
    expect(page.locator(".you")).to_have_count(1)
    send.click()
    expect(answer).to_have_text(["A <b>hash</b> map", "Second"])
    assert [prompt for _, prompt in writer.prompts] == ["What is <i>this</i>?\nTell me", "Next"]

    expect(send).to_be_enabled()
    box.fill("More")
    send.click()
    expect(answer.last).to_contain_text("line 59")
    turns = page.locator("#turns")
    left = turns.evaluate("box => box.scrollHeight - box.scrollTop - box.clientHeight")
    assert left < 2  # it follows the answer


class Failing(FakeModelClient):
    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        if prompt == "fail":
            raise ModelError("Claude did not answer: <b>overloaded</b>")
        return super().next_answer(role, prompt)


@pytest.mark.parametrize("writer", [Failing({"interviewer": [["One"], ["Two"], ["cut off"] * 99]})])
def test_the_chat_says_when_an_answer_fails_or_the_connection_is_lost(
    page: Page, writer: Failing
) -> None:
    connections: list[WebSocketRoute] = []

    def pass_on(route: WebSocketRoute) -> None:
        route.connect_to_server()
        connections.append(route)

    page.route_web_socket(re.compile("/ws$"), pass_on)
    page.reload()
    box = open_chat(page)
    send = page.get_by_role("button", name="Send")
    connections[0].close()
    expect(page.locator("#status")).to_contain_text("Not connected")
    expect(send).to_be_disabled()
    expect(page.locator("#status")).to_contain_text("Connected")
    expect(page.locator(".turn")).to_have_count(0)  # nothing was said, so nothing is lost

    box.fill("fail")
    box.press("Enter")
    note = page.locator(".note p")
    expect(note).to_contain_text("Claude did not answer: <b>overloaded</b>")
    expect(page.locator(".claude")).to_have_count(0)  # no empty answer is left
    for words, answer in (("a", "One"), ("b", "Two")):
        expect(send).to_be_enabled()
        box.fill(words)
        box.press("Enter")
        expect(page.locator(".claude p").last).to_have_text(answer)

    writer.delay = 0.2
    expect(send).to_be_enabled()
    box.fill("c")
    box.press("Enter")
    expect(page.locator(".claude p").last).to_contain_text("cut off")
    connections[1].close()
    expect(note.last).to_contain_text("The connection to the app was lost.")
    expect(page.locator("#chat-state")).to_be_empty()
    expect(send).to_be_enabled()  # connected again
    expect(note).to_have_count(2)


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
