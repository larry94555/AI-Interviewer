"""Interviews over the WebSocket of the real server, with a stand-in for Claude."""

import asyncio
import json
import os
import re
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, FakeModelSession, ScriptedAnswer, fake_app
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from test_grader import Grader
from test_interview_store import events, models, save_tree, settings, workspace  # noqa: F401
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol
from websockets.sync.client import ClientConnection, connect

from interviewer import cli, controller, server
from interviewer.accuracy import accuracy
from interviewer.ask import PROMPTS_VERSION, SILENCE_PROMPT
from interviewer.config import SETTINGS, Settings
from interviewer.controller import Controller, LiveInterview
from interviewer.interview_store import Interview, InterviewError, LiveScores, load_interview
from interviewer.model import ModelError
from interviewer.pipeline import Pipeline
from interviewer.policy import TARGET_ACCURACY
from interviewer.regenerate import Regenerator
from interviewer.score import Grade, reported_mastery, topic_scores
from interviewer.scoring_inputs import load_grading
from interviewer.server import HOST, new_server
from interviewer.transcript_page import transcript_page
from interviewer.tree import load_tree

URL = f"http://{HOST}:8760"
WS = f"ws://{HOST}:8760/ws"
Message = dict[str, Any]


@pytest.fixture(autouse=True)
def graded(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The folders of the interviews that would be graded now: tests/test_pipeline.py does that."""
    folders: list[Path] = []
    monkeypatch.setattr(Pipeline, "start", lambda _, folder: folders.append(folder))
    return folders


class Claude(FakeModelClient):
    """Grades by the script and always asks a question, unless the interview is over.

    An error in the script is raised after half of the answer. It knows which sessions are open:
    ``start_up`` is how long it takes to open one, and ``clean_up`` to close one.
    """

    def __init__(
        self, *script: str | Exception, delay: float = 0, start_up: float = 0, clean_up: float = 0
    ) -> None:
        super().__init__({}, delay)
        self.script = iter(script)
        self.start_up = start_up
        self.clean_up = clean_up
        self.events: list[str] = []
        self.asked = 0

    @asynccontextmanager
    async def open_session(self, *args: Any, **kwargs: Any) -> AsyncIterator[FakeModelSession]:
        self.events.append("starting")
        try:
            await asyncio.sleep(self.start_up)
            async with super().open_session(*args, **kwargs) as session:
                yield session
        finally:
            self.events.append("closing")
            await asyncio.sleep(self.clean_up)
            self.events.append("closed")

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        self.prompts.append((role, prompt))
        first = "there is no answer to grade" in prompt
        entry = "" if first else next(self.script, "Met")
        if isinstance(entry, Exception):
            return _Broken(["Met\n", "Half of "], entry)
        line = [f"{entry}\n"] if entry else []
        over = re.search(r"If your grade is (.*), the interview is over", prompt)
        if over and entry in over[1].split(" or "):
            return [*line, "Thank you."]
        self.asked += 1
        return [*line, "Well. ", "Question ", f"{self.asked}?"]


class _Broken(list[str]):
    def __init__(self, pieces: list[str], error: Exception) -> None:
        super().__init__(pieces)
        self.error = error

    def __iter__(self) -> Iterator[str]:
        yield from super().__iter__()
        raise self.error


@contextmanager
def page(claude: FakeModelClient) -> Iterator[WebSocketTestSession]:
    client = TestClient(fake_app(claude), base_url=URL, headers={"origin": URL})
    with client.websocket_connect(WS) as websocket:
        assert websocket.receive_json()["type"] == "hello"
        assert until(websocket, "idle") == []
        yield websocket


asked: dict[int, int] = {}  # the question that each page has to answer


def answer(websocket: WebSocketTestSession, text: str) -> None:
    websocket.send_json({"type": "answer", "text": text, "question": asked[id(websocket)]})


def typing(websocket: WebSocketTestSession) -> None:
    websocket.send_json({"type": "typing", "question": asked[id(websocket)]})


def until(websocket: WebSocketTestSession, state: str) -> list[Message]:
    """All that the server sends before it says this state, without the other states."""
    messages: list[Message] = []
    while (message := websocket.receive_json()).get("state") != state:
        # Nothing follows until the page says what to do, so the test would wait for ever.
        assert message.get("state") != "failed", messages
        messages.append(message)
    if state == "listening":
        asked[id(websocket)] = message["question"]
    return [message for message in messages if message["type"] != "state"]


def spoken(messages: list[Message]) -> str:
    assert messages[-1] == {"type": "end"}
    return "".join(message["text"] for message in messages[:-1])


def begin(websocket: WebSocketTestSession, workspace: Path) -> str:  # noqa: F811
    websocket.send_json({"type": "start", "content": workspace.name})
    return spoken(until(websocket, "listening"))


def say(websocket: WebSocketTestSession, text: str) -> str:
    answer(websocket, text)
    return spoken(until(websocket, "listening"))


def the_interview(settings: Settings) -> Interview:  # noqa: F811
    [folder] = [folder for folder in settings.interviews_dir.iterdir() if folder.is_dir()]
    return load_interview(folder)


def said(interview: Interview) -> list[tuple[str, str | None]]:
    return [(turn.text, turn.kind) for turn in interview.turns]


def test_an_interview_is_asked_answered_ended_and_saved(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    graded: list[Path],
) -> None:
    claude = Claude("Met", "Follow up", "Not met")
    with page(claude) as websocket:
        assert claude.events == []  # nothing is started before the interview
        assert begin(websocket, workspace) == "Well. Question 1?"
        typing(websocket)
        time.sleep(0.1)  # the clock of Windows can take 16 ms to go on
        assert say(websocket, " Secret one ") == "Well. Question 2?"
        assert say(websocket, "Secret two") == "Well. Question 3?"
        assert say(websocket, "Secret three") == "Well. Question 4?"
        websocket.send_json({"type": "finish"})
        [note] = until(websocket, "idle")
        assert note["type"] == "note" and "You ended it." in note["message"]
        assert str(the_interview(settings).folder) in note["message"]
        assert note["interview"] == the_interview(settings).folder.name
        assert graded == [the_interview(settings).folder]
        answer(websocket, "Too late")  # nothing happens
    assert claude.events == ["starting", "closing", "closed"]  # one session for all of it
    assert "Speak English" in claude.system_prompts[0]

    interview = the_interview(settings)
    assert said(interview) == [
        ("Well. Question 1?", None),
        ("Secret one", None),
        ("Well. Question 2?", None),
        ("Secret two", None),
        ("Well. Question 3?", "Follow up"),
        ("Secret three", None),
        ("Well. Question 4?", None),
    ]
    assert [move.turn for move in interview.moves] == [1, 3, 7]
    assert interview.turns[1].started < interview.turns[1].ended  # since the typing began
    assert interview.end and interview.end.reason == "user"
    assert interview.end.left_open == interview.moves[-1].claim_id
    # The last grade was saved with the last move, so the end does not repeat it.
    grades = [move.live and (move.live.claim_id, move.live.grade) for move in interview.moves]
    first, second, _ = (move.claim_id for move in interview.moves)
    assert grades == [None, (first, "Met"), (second, "Not met")]
    assert interview.end.live is None
    info = interview.info
    assert (info.language, info.minutes, info.target_accuracy) == ("ENGLISH", 30, 90)
    assert (info.prompts, info.expected_questions) == (PROMPTS_VERSION, 25)

    [start] = events(settings, "interview.start")
    assert (start["minutes"], start["target"]) == (30, 90)
    assert [turn["number"] for turn in events(settings, "interview.turn")] == [1, 2, 3, 4, 5, 6, 7]
    [end] = events(settings, "interview.end")
    assert (end["reason"], end["questions"]) == ("user", 3)
    assert "Secret" not in settings.log_file.read_text("utf-8")


def test_when_the_time_is_up_the_last_answer_still_counts(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(controller, "MINUTE", 0.01)
    claude = Claude("Met")
    with page(claude) as websocket:
        begin(websocket, workspace)
        time.sleep(0.4)
        answer(websocket, "The last answer")
        *goodbye, note = until(websocket, "idle")
        assert spoken(goodbye) == "Thank you."
        assert "The time is up." in note["message"]
    assert "Follow up" not in claude.prompts[-1][1]  # no time for that
    interview = the_interview(settings)
    assert said(interview)[1:] == [("The last answer", None), ("Thank you.", None)]
    assert len(interview.moves) == 1
    assert interview.end and (interview.end.reason, interview.end.left_open) == ("time", None)
    # No move follows the last answer, so only the end has its grade.
    assert interview.end.live and interview.end.live.grade == "Met"
    assert interview.end.live.claim_id == interview.moves[0].claim_id


def test_it_ends_early_once_all_that_it_can_reach_is_covered(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    Path("interviewer.toml").write_text("target_accuracy = 1\ninterview_minutes = 240", "utf-8")
    topics = len(load_tree(workspace / "topics.json").topics)
    with page(Claude(*["Not met"] * topics)) as websocket:
        begin(websocket, workspace)
        for _ in range(topics - 1):
            say(websocket, "Hm")
        answer(websocket, "Hm")
        assert "Every topic" in until(websocket, "idle")[-1]["message"]
    interview = the_interview(settings)
    assert interview.end and interview.end.reason == "target"
    assert len(interview.moves) == topics
    assert interview.info.minutes == 240  # as in the file now, not when the app started


def test_each_move_is_saved_with_the_live_scores_and_coverage_ends_the_interview(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    """With the target of 90. No subtopic opens up, because no answer is good."""
    Path("interviewer.toml").write_text("interview_minutes = 240", "utf-8")
    given: list[Grade] = ["Partially met", "Not answered"]  # then only Not met
    script = [given[0], "Rephrase", "Follow up", given[1]]  # the two steps give no grade
    with page(Claude(*script, *["Not met"] * 200)) as websocket:
        begin(websocket, workspace)
        note = None
        while not note:
            answer(websocket, "Hm")
            while (message := websocket.receive_json()).get("state") != "listening":
                if message["type"] == "note":
                    note = message["message"]
                    break
            else:
                asked[id(websocket)] = message["question"]
        until(websocket, "idle")
    assert "Every topic" in note

    interview = the_interview(settings)
    first, *others = interview.moves
    assert interview.end and interview.end.live
    assert first.live is None  # nothing was answered yet
    saved = [*(move.live for move in others), interview.end.live]
    grades: dict[str, Grade] = {}
    for move, live in zip(interview.moves, saved, strict=True):
        grades[move.claim_id] = given.pop(0) if given else "Not met"
        scores = topic_scores(interview.tree, grades)
        assert live == LiveScores(
            claim_id=move.claim_id,
            grade=grades[move.claim_id],
            mastery=reported_mastery(scores),
            accuracy=accuracy(scores).reported(),
        )
    # Every main topic is covered, and none of them by a single answer.
    chances = [topic.reported() for topic in accuracy(scores).topics]
    assert len(chances) == len(interview.tree.topics) < len(grades)
    assert min(chances) >= TARGET_ACCURACY

    updates = events(settings, "live.update")
    assert [(u["answers"], u["mastery"], u["accuracy"]) for u in updates] == [
        (number, live.mastery, live.accuracy) for number, live in enumerate(saved, 1) if live
    ]


def test_silence_gets_the_prompt_and_then_the_question_in_other_words(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(controller, "SILENCE_SECONDS", 0.5)
    with page(Claude("Rephrase", "Met")) as websocket:
        begin(websocket, workspace)
        for _ in range(4):  # nobody who types is interrupted
            time.sleep(0.3)
            typing(websocket)
        silent = until(websocket, "listening")
        assert [m.get("text") for m in silent[:2]] == [SILENCE_PROMPT, None]
        assert spoken(silent[2:]) == "Well. Question 2?"
        say(websocket, "Now I know")
        websocket.send_json({"type": "finish"})
        until(websocket, "idle")
    assert said(the_interview(settings))[:5] == [
        ("Well. Question 1?", None),
        (SILENCE_PROMPT, "Silence prompt"),
        ("", "No answer"),
        ("Well. Question 2?", "Rephrase"),
        ("Now I know", None),
    ]


def test_while_the_voice_speaks_it_is_no_silence_and_no_answer_has_begun(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    again: list[bool] = []  # whether the silence starts again
    playing = LiveInterview.playing

    def watch(self: LiveInterview, question: int) -> None:
        before = self._said.qsize()
        playing(self, question)
        again.append(self._said.qsize() > before)

    monkeypatch.setattr(LiveInterview, "playing", watch)
    with page(Claude()) as websocket:
        begin(websocket, workspace)
        number = asked[id(websocket)]
        for question in (number, number - 1):
            websocket.send_json({"type": "playing", "question": question})
        say(websocket, "My answer")
    assert again == [True, False]
    spoken_answer = the_interview(settings).turns[1]
    assert spoken_answer.started == spoken_answer.ended


def test_a_question_that_is_not_clear_is_asked_in_other_words(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As in Larry's first interview, if Claude says Not answered, which it cannot be yet."""
    monkeypatch.setattr(controller, "SILENCE_SECONDS", 0.5)
    with page(Claude("Not answered", "Not answered")) as websocket:
        begin(websocket, workspace)
        assert websocket.receive_json()["text"] == SILENCE_PROMPT
        assert websocket.receive_json() == {"type": "end"}
        unclear = "It is not clear. What type of answer are you looking for?"
        assert say(websocket, unclear) == "Well. Question 3?"
        websocket.send_json({"type": "finish"})
        until(websocket, "idle")
    interview = the_interview(settings)
    assert said(interview)[1:] == [
        (SILENCE_PROMPT, "Silence prompt"),
        (unclear, None),
        ("Well. Question 3?", "Rephrase"),
    ]
    assert len(interview.moves) == 1


def test_an_answer_with_typing_right_after_it_does_not_block_the_app(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hear = LiveInterview.hear

    def hear_and_type(self: LiveInterview, text: str, question: int) -> bool:
        taken = hear(self, text, question)
        self._said.put_nowait(None)  # Codex's example: a message of the typing comes after it
        return taken

    monkeypatch.setattr(LiveInterview, "hear", hear_and_type)
    with page(Claude()) as websocket:
        begin(websocket, workspace)
        old = asked[id(websocket)]
        assert say(websocket, "My answer") == "Well. Question 2?"
        # An answer to the question before, which crossed with this one, is not taken for it.
        websocket.send_json({"type": "typing", "question": old})
        websocket.send_json({"type": "answer", "text": "Late", "question": old})
        assert "too late" in websocket.receive_json()["message"]
        say(websocket, "The right one")
    texts = [text for text, _ in said(the_interview(settings))]
    assert "Late" not in texts and "The right one" in texts


@pytest.mark.parametrize("by", ["finish", "close"])
def test_an_answer_that_was_sent_is_saved_although_the_interview_is_ended(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    by: str,
) -> None:
    hear = LiveInterview.hear

    def hear_and_stop(self: LiveInterview, text: str, question: int) -> bool:
        taken = hear(self, text, question)
        self.stop("user" if by == "finish" else "closed")  # before the answer can be read
        return taken

    monkeypatch.setattr(LiveInterview, "hear", hear_and_stop)
    with page(Claude()) as websocket:
        begin(websocket, workspace)
        answer(websocket, "My answer")
        until(websocket, "idle")
    interview = the_interview(settings)
    assert said(interview)[-1] == ("My answer", None)
    assert interview.end and interview.end.left_open is None


def test_what_was_shown_of_a_question_is_saved_when_the_interview_is_ended(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    with page(Claude(delay=0.3)) as websocket:
        websocket.send_json({"type": "start", "content": workspace.name})
        while websocket.receive_json()["type"] != "text":
            pass
        websocket.send_json({"type": "finish"})
        until(websocket, "idle")
    interview = the_interview(settings)
    assert [(turn.text, turn.interrupted_at) for turn in interview.turns] == [("Well. ", 6)]
    assert interview.end and interview.end.left_open == interview.moves[0].claim_id


@pytest.mark.alone
def test_a_draft_cannot_keep_the_interview_going_after_its_time(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(controller, "MINUTE", 0.01)
    monkeypatch.setattr(controller, "GRACE_SECONDS", 1)
    claude = Claude()
    with page(claude) as websocket:
        begin(websocket, workspace)
        start = time.monotonic()
        for _ in range(4):
            typing(websocket)
            time.sleep(0.2)
        [note] = until(websocket, "idle")
        assert 0.9 < time.monotonic() - start < 5
        assert "The time is up." in note["message"]
    assert len(claude.prompts) == 1
    end = the_interview(settings).end
    assert end and end.reason == "time" and end.left_open


def test_no_question_comes_after_the_time_not_even_one_that_claude_was_writing(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(controller, "MINUTE", 0.02)  # 0.6 seconds in all
    claude = Claude("Met", "Met")
    with page(claude) as websocket:
        begin(websocket, workspace)
        claude.delay = 0.5  # the first word comes after 1 second
        answer(websocket, "My answer")
        *goodbye, _ = until(websocket, "idle")
        assert spoken(goodbye) == "Thank you."
    assert len(claude.prompts) == 3
    interview = the_interview(settings)
    assert [text for text, _ in said(interview)[1:]] == ["My answer", "Thank you."]
    assert len(interview.moves) == 1


@pytest.mark.parametrize("still_full", [False, True])
def test_ending_after_a_failed_save_tries_it_once_more(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    graded: list[Path],
    still_full: bool,
) -> None:
    def full(_: int) -> None:
        raise OSError(28, "No space left on device")

    with page(Claude()) as websocket:
        begin(websocket, workspace)
        with monkeypatch.context() as patch:
            patch.setattr(os, "fsync", full)
            answer(websocket, "My answer")
            until(websocket, "failed")
            if still_full:
                websocket.send_json({"type": "finish"})
                messages = until(websocket, "idle")
        if not still_full:
            websocket.send_json({"type": "finish"})
            messages = until(websocket, "idle")
    interview = the_interview(settings)
    assert interview.end
    texts = [text for text, _ in said(interview)]
    if still_full:
        assert "The last thing said is not saved" in messages[0]["message"]
        assert texts == ["Well. Question 1?"]  # and the end agrees with it
        assert interview.end.left_open == interview.left_open is not None
        assert interview.end.incomplete
        assert graded == []  # the answer is missing, so not without asking
        assert "not graded by itself" in messages[1]["message"]
        assert messages[1]["interview"] is None
    else:
        assert texts == ["Well. Question 1?", "My answer"]
        assert interview.end.left_open is None
        assert not interview.end.incomplete
        assert graded == [interview.folder]


def test_an_end_that_is_not_saved_is_not_reported_as_saved(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_: object) -> None:
        raise InterviewError("cannot write end.json")

    monkeypatch.setattr(Interview, "finish", fail)
    with page(Claude()) as websocket:
        begin(websocket, workspace)
        websocket.send_json({"type": "finish"})
        [error] = until(websocket, "idle")
    assert error["type"] == "error" and "its end is not saved" in error["message"]
    assert the_interview(settings).end is None


@pytest.mark.parametrize("by", ["failure", "stop"])
def test_a_silence_that_was_waited_out_is_saved_before_claude_goes_on(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    by: str,
) -> None:
    monkeypatch.setattr(controller, "SILENCE_SECONDS", 0.2)
    claude = Claude(ModelError("overloaded") if by == "failure" else "Rephrase")
    with page(claude) as websocket:
        begin(websocket, workspace)
        if by == "failure":
            until(websocket, "failed")
        else:
            claude.delay = 60
            wait_for(lambda: len(claude.prompts) == 2)
        websocket.send_json({"type": "finish"})
        until(websocket, "idle")
    interview = the_interview(settings)
    assert (interview.turns[2].speaker, interview.turns[2].kind) == ("app", "No answer")
    assert interview.end and interview.end.left_open is None


def test_what_is_clicked_while_an_interview_is_prepared(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepare = Controller._prepare
    preparing, go_on = threading.Event(), threading.Event()

    def slowly(self: Controller, content: str) -> tuple[Interview, dict[str, str]]:
        preparing.set()
        assert go_on.wait(timeout=10)
        return prepare(self, content)

    monkeypatch.setattr(Controller, "_prepare", slowly)
    claude = Claude()
    with page(claude) as websocket:
        for _ in range(2):  # the second must not start another one later on
            websocket.send_json({"type": "start", "content": workspace.name})
        assert preparing.wait(timeout=10)
        websocket.send_json({"type": "finish"})
        websocket.send_json({"type": "shout"})  # its answer shows that all of them were read
        assert websocket.receive_json()["state"] == "busy"
        assert websocket.receive_json()["type"] == "error"
        go_on.set()
        assert "You ended it." in until(websocket, "idle")[-1]["message"]
        time.sleep(0.3)
    interview = the_interview(settings)  # only one
    assert interview.end and interview.end.reason == "user"
    assert claude.events == []


def test_after_a_failure_the_interview_goes_on_when_the_user_says_so(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    claude = Claude(ModelError("Claude did not answer: overloaded"), "Met")
    with page(claude) as websocket:
        begin(websocket, workspace)
        answer(websocket, "My answer")
        messages = until(websocket, "failed")
        assert messages[-1] == {"type": "error", "message": "Claude did not answer: overloaded"}
        answer(websocket, "Hello?")  # nobody listens
        assert "too late" in websocket.receive_json()["message"]
        websocket.send_json({"type": "retry"})
        assert spoken(until(websocket, "listening")) == "Well. Question 2?"
    assert claude.events == ["starting", "closing", "closed"] * 2
    assert all("My answer" in prompt for _, prompt in claude.prompts[1:])
    # What was shown of the failed question is saved too, as interrupted.
    interview = the_interview(settings)
    assert [(turn.text, turn.interrupted_at) for turn in interview.turns] == [
        ("Well. Question 1?", None),
        ("My answer", None),
        ("Half of ", 8),
        ("Well. Question 2?", None),
    ]


def test_a_failed_save_is_tried_again_and_loses_nothing(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def full(_: int) -> None:
        raise OSError(28, "No space left on device")

    with page(Claude()) as websocket:
        begin(websocket, workspace)
        with monkeypatch.context() as patch:
            patch.setattr(os, "fsync", full)
            answer(websocket, "My answer")
            assert "No space left" in until(websocket, "failed")[-1]["message"]
        websocket.send_json({"type": "retry"})
        until(websocket, "listening")
    assert said(the_interview(settings))[1] == ("My answer", None)


def test_each_interview_is_a_run_of_its_own_and_a_cap_can_end_it(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    Path("models.toml").write_text("[caps.run]\nall = 1\n", "utf-8")
    with page(Claude()) as websocket:
        for number in range(2):
            begin(websocket, workspace)
            websocket.send_json({"type": "start", "content": workspace.name})  # it goes on
            answer(websocket, "a")
            stopped = until(websocket, "failed")[-1]
            assert "the cap of 1 per run for all models together" in stopped["message"]
            websocket.send_json({"type": "finish"})
            until(websocket, "idle")
            [folder] = settings.interviews_dir.glob("2*")
            folder.rename(folder.with_name(f"done-{number}"))  # same second


def test_why_an_interview_cannot_start_is_said(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    tree = load_tree(workspace / "topics.json")
    save_tree(workspace, tree.model_copy(update={"needs_review": True}))
    with page(Claude()) as websocket:
        for content, reason in ((workspace.name, "still to be looked over"), ("../x", "")):
            websocket.send_json({"type": "start", "content": content})
            [error] = until(websocket, "idle")
            assert error["type"] == "error" and reason in error["message"]
    assert len(events(settings, "interview.start_failed")) == 2


def test_the_default_target_is_the_one_that_the_policy_was_tested_with() -> None:
    assert SETTINGS["target_accuracy"].default == TARGET_ACCURACY == 90


@pytest.fixture
def voiced(monkeypatch: pytest.MonkeyPatch) -> None:
    """A voice that needs a second for each sentence, with the silence after it."""
    sound = bytes(2 * 1250), 1000
    monkeypatch.setattr(server, "load_voice", lambda folder: lambda sentence: sound)


def voice_on(websocket: WebSocketTestSession) -> None:
    websocket.send_json({"type": "voice", "on": True})
    assert websocket.receive_json() == {"type": "voice", "on": True}


def barge_in(websocket: WebSocketTestSession, settings: Settings, played: float) -> None:  # noqa: F811
    """Returns once the app has dealt with it."""
    before = len(events(settings, "bargein.silent"))
    websocket.send_json({"type": "barge_in", "by": "typing", "played": played, "delay": 0.02})
    wait_for(lambda: len(events(settings, "bargein.silent")) > before)


@pytest.fixture
def pieces(monkeypatch: pytest.MonkeyPatch) -> threading.Semaphore:
    """One for each piece that Claude may still send, and one for the end of its answer."""
    pieces = threading.Semaphore(0)

    async def wait(self: FakeModelSession) -> None:
        while not pieces.acquire(blocking=False):
            await asyncio.sleep(0.01)

    monkeypatch.setattr(FakeModelSession, "_wait", wait)
    return pieces


def until_text(websocket: WebSocketTestSession, text: str) -> None:
    while websocket.receive_json().get("text") != text:
        pass


def texts(messages: list[Message]) -> str:
    return "".join(message["text"] for message in messages if message["type"] == "text")


def test_a_whole_question_that_the_user_breaks_into_counts_as_asked(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    voiced: None,
) -> None:
    claude = Claude("Met")
    with page(claude) as websocket:
        voice_on(websocket)
        websocket.send_json({"type": "start", "content": workspace.name})
        until(websocket, "listening")
        while websocket.receive_json() != {"type": "speech", "on": False}:
            pass  # until all the sound is sent
        barge_in(websocket, settings, 1.5)
        answer(websocket, "I know that one")
        assert texts(until(websocket, "listening")) == "Well. Question 2?"
        answer(websocket, "And this")
        until(websocket, "listening")
    first, known, second, other, _ = the_interview(settings).turns
    assert (first.text, first.interrupted_at) == ("Well. Question 1?", None)
    assert known.previous_cut_at == len("Well. ")  # a quarter of a second into the question
    assert [turn.previous_cut_at for turn in (first, second, other)] == [None] * 3
    assert "They could read the rest." in claude.prompts[1][1]
    assert "They could read the rest." not in claude.prompts[2][1]
    [silent] = events(settings, "bargein.silent")
    assert silent["seconds"] == 0.02 and not silent["stops_claude"]


@pytest.mark.parametrize("more", ["Also this", ""])
def test_breaking_into_what_claude_is_writing_stops_it_and_adds_to_the_answer(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    voiced: None,
    pieces: threading.Semaphore,
    more: str,
) -> None:
    monkeypatch.setattr(controller, "BARGE_IN_SECONDS", 20 if more else 0.1)
    claude = Claude("Met", "Partially met")
    with page(claude) as websocket:
        voice_on(websocket)
        websocket.send_json({"type": "start", "content": workspace.name})
        pieces.release(4)
        until(websocket, "listening")
        answer(websocket, "My answer")
        pieces.release(3)  # the grade, and two pieces of the text
        until_text(websocket, "Question ")
        barge_in(websocket, settings, 0)
        pieces.release(20)
        assert texts(until(websocket, "listening")) == ""  # nothing more of it
        if more:
            answer(websocket, more)
        assert texts(until(websocket, "listening")) == "Well. Question 3?"
    interview = the_interview(settings)
    turns = [(turn.speaker, turn.text, turn.interrupted_at) for turn in interview.turns]
    assert turns == [
        ("interviewer", "Well. Question 1?", None),
        ("user", "My answer", None),
        ("interviewer", "Well. Question ", 15),  # all that the page showed
        *([("user", more, None)] if more else []),
        ("interviewer", "Well. Question 3?", None),
    ]
    assert interview.turns[3].previous_cut_at == 0  # none of it was spoken
    first, second = interview.moves  # the response that was broken off chose nothing
    assert second.turn == len(turns) and second.live and second.live.grade == "Partially met"
    prompt = claude.prompts[-1][1]
    assert "\n".join(filter(None, ["My answer", more])) + "\n" in prompt
    assert "You had begun to respond" in prompt
    assert events(settings, "bargein.silent")[0]["stops_claude"]


class LeakFinder(Grader):
    """Finds that the third turn gave the first claim away, in words that were only shown."""

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        answer = super().next_answer(role, prompt)
        if not prompt.startswith("The statements:"):
            return answer
        claim = prompt.split("\n")[2].split(" ")[0]
        return {"leaks": [{"claim": claim, "turn": 3, "words": "Question"}]}


def test_a_leak_that_was_shown_but_not_spoken_is_found(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    voiced: None,
    pieces: threading.Semaphore,
) -> None:
    with page(Claude("Met", "Met")) as websocket:
        voice_on(websocket)
        websocket.send_json({"type": "start", "content": workspace.name})
        pieces.release(4)
        until(websocket, "listening")
        answer(websocket, "My answer")
        pieces.release(3)
        until_text(websocket, "Question ")
        barge_in(websocket, settings, 0)
        pieces.release(20)
        until(websocket, "listening")
        answer(websocket, "I read that it caches it")
        until(websocket, "listening")
        websocket.send_json({"type": "finish"})
        until(websocket, "idle")
    folder = the_interview(settings).folder
    grader = LeakFinder()
    monkeypatch.setattr(cli, "AgentSdkClient", lambda _: grader)
    assert cli.main(["grade", str(folder)]) == 0
    grading = load_grading(folder)
    assert grading and grading.leaks
    assert [(leak.turn, leak.quote) for leak in grading.leaks] == [(3, "Question")]
    assert all("Well. Question " in prompt for prompt in grader.asked[:3])  # the final grades too
    shown = transcript_page(the_interview(settings))
    assert "only on the screen:</p><p>Well. Question</p>" in shown


def repeat(websocket: WebSocketTestSession) -> None:
    question = asked[id(websocket)]
    websocket.send_json({"type": "control", "control": "repeat", "question": question})


def until_sent(websocket: WebSocketTestSession) -> int:
    """How many sentences come until all the sound of a text is sent."""
    sounds = 0
    while (message := websocket.receive_json()) != {"type": "speech", "on": False}:
        assert message["type"] in ("speech", "audio", "interrupt")
        sounds += message["type"] == "audio"
    return sounds


@pytest.mark.parametrize(
    ("before", "after", "heard"),
    [
        (0, None, None),  # the second time, the user hears all of it
        (0, 1.5, len("Well. ")),
        (1.5, 0, len("Well. ")),  # what they heard the first time still counts
        (None, 0, None),
    ],
)
def test_the_question_is_repeated_without_a_call_to_claude(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    voiced: None,
    before: float | None,
    after: float | None,
    heard: int | None,
) -> None:
    claude = Claude("Met")
    with page(claude) as websocket:
        voice_on(websocket)
        websocket.send_json({"type": "start", "content": workspace.name})
        until(websocket, "listening")
        until_sent(websocket)
        if before is not None:
            barge_in(websocket, settings, before)
        repeat(websocket)
        assert until_sent(websocket) == 2
        if after is not None:
            barge_in(websocket, settings, after)
        websocket.send_json({"type": "speech", "on": False})  # as the page does in both cases
        assert len(claude.prompts) == 1
        answer(websocket, "I know that one")
        assert texts(until(websocket, "listening")) == "Well. Question 2?"
    first, known, *_ = the_interview(settings).turns
    assert (first.text, known.text) == ("Well. Question 1?", "I know that one")
    assert known.previous_cut_at == heard
    assert ("They could read the rest." in claude.prompts[1][1]) == (heard is not None)
    [control] = events(settings, "control.spoken")
    assert control["control"] == "repeat"


def test_the_question_is_repeated_and_not_the_prompt_after_it(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said: list[str] = []

    def speak(sentence: str) -> tuple[bytes, int]:
        said.append(sentence)
        return bytes(2), 1000

    monkeypatch.setattr(server, "load_voice", lambda folder: speak)
    monkeypatch.setattr(controller, "SILENCE_SECONDS", 1)
    with page(Claude()) as websocket:
        voice_on(websocket)
        websocket.send_json({"type": "start", "content": workspace.name})
        until(websocket, "listening")
        until_text(websocket, SILENCE_PROMPT)
        repeat(websocket)
        wait_for(lambda: said[-2:] == ["Well.", "Question 1?"] and len(said) > 3)


@pytest.mark.parametrize(
    ("end", "heard"),
    [
        ({"type": "speech", "on": False}, None),
        ({"type": "barge_in", "by": "typing", "played": 1.5, "delay": 0}, len("Well. ")),
        ({"type": "voice", "on": False}, 0),  # nobody knows how much was heard of it
    ],
)
def test_what_is_heard_of_a_question_after_the_prompt_is_saved_too(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    voiced: None,
    end: Message,
    heard: int | None,
) -> None:
    monkeypatch.setattr(controller, "SILENCE_SECONDS", 1)
    claude = Claude()
    with page(claude) as websocket:
        voice_on(websocket)
        websocket.send_json({"type": "start", "content": workspace.name})
        until(websocket, "listening")
        until_sent(websocket)
        barge_in(websocket, settings, 0)
        until_text(websocket, SILENCE_PROMPT)  # with it, the cut of the question is saved
        while websocket.receive_json() != {"type": "speech", "on": False}:
            pass
        wait(websocket)
        repeat(websocket)
        assert until_sent(websocket) == 2
        websocket.send_json(end)
        websocket.send_json({"type": "speech", "on": False})
        answer(websocket, "I know that one")
        until(websocket, "listening")
    interview = the_interview(settings)
    question, prompt, known, _ = interview.turns
    assert (prompt.text, prompt.previous_cut_at) == (SILENCE_PROMPT, 0)
    assert known.previous_cut_at is None  # of the prompt
    changed = (known.repeated_turn, known.repeated_cut_at)
    assert changed == ((None, None) if heard == 0 else (question.number, heard))
    assert transcript_page(interview).count("only on the screen") == (heard is not None)
    asked_next = claude.prompts[-1][1]
    assert ("before they heard any of it" in asked_next) == (heard == 0)
    assert ("when they had heard only this" in asked_next) == bool(heard)


def wait(websocket: WebSocketTestSession) -> None:
    question = asked[id(websocket)]
    websocket.send_json({"type": "control", "control": "wait", "question": question})


def test_after_wait_no_silence_counts_until_the_answer(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(controller, "SILENCE_SECONDS", 0.5)
    with page(Claude()) as websocket:
        begin(websocket, workspace)
        wait(websocket)  # and nothing more comes from the page
        time.sleep(1.5)
        assert say(websocket, "Now I know") == "Well. Question 2?"
        until_text(websocket, SILENCE_PROMPT)  # it was only for that question
    assert said(the_interview(settings))[:2] == [("Well. Question 1?", None), ("Now I know", None)]


def test_wait_does_not_stop_the_clock(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(controller, "MINUTE", 0.01)
    monkeypatch.setattr(controller, "GRACE_SECONDS", 1)
    with page(Claude()) as websocket:
        begin(websocket, workspace)
        wait(websocket)
        assert "The time is up." in until(websocket, "idle")[-1]["message"]


def test_without_the_voice_the_app_says_where_the_question_is(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    with page(Claude()) as websocket:
        begin(websocket, workspace)
        asked[id(websocket)] += 1
        repeat(websocket)  # not the question that is open, so nothing comes
        asked[id(websocket)] -= 1
        repeat(websocket)
        note = websocket.receive_json()
        assert note["type"] == "note" and "only on the page" in note["message"]
        assert say(websocket, "I read it") == "Well. Question 2?"


def test_asked_to_repeat_what_was_not_complete_claude_goes_on_at_once(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    voiced: None,
    pieces: threading.Semaphore,
) -> None:
    monkeypatch.setattr(controller, "BARGE_IN_SECONDS", 1000)
    with page(Claude()) as websocket:
        voice_on(websocket)
        websocket.send_json({"type": "start", "content": workspace.name})
        pieces.release(4)
        until(websocket, "listening")
        answer(websocket, "My answer")
        pieces.release(3)
        until_text(websocket, "Question ")
        barge_in(websocket, settings, 0)
        pieces.release(20)
        until(websocket, "listening")
        repeat(websocket)
        assert texts(until(websocket, "listening")) == "Well. Question 3?"
    assert [t.text for t in the_interview(settings).turns if t.speaker == "user"] == ["My answer"]


def test_the_first_question_is_written_to_its_end_when_the_user_breaks_in(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    voiced: None,
    pieces: threading.Semaphore,
) -> None:
    with page(Claude()) as websocket:
        voice_on(websocket)
        websocket.send_json({"type": "start", "content": workspace.name})
        pieces.release(2)
        until_text(websocket, "Question ")
        barge_in(websocket, settings, 0)
        pieces.release(20)
        assert texts(until(websocket, "listening")) == "1?"
        answer(websocket, "My answer")
        until(websocket, "listening")
    first, second, *_ = the_interview(settings).turns
    assert first.interrupted_at is None and second.previous_cut_at == 0


def test_when_claude_cannot_be_stopped_the_rest_is_not_used(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    voiced: None,
    pieces: threading.Semaphore,
) -> None:
    async def fail(self: FakeModelSession) -> None:
        raise RuntimeError("no connection")

    monkeypatch.setattr(FakeModelSession, "interrupt", fail)
    with page(Claude()) as websocket:
        voice_on(websocket)
        websocket.send_json({"type": "start", "content": workspace.name})
        pieces.release(4)
        until(websocket, "listening")
        answer(websocket, "My answer")
        pieces.release(3)  # the grade, and two pieces of the text
        until_text(websocket, "Question ")
        barge_in(websocket, settings, 0)
        pieces.release(20)
        assert texts(until(websocket, "listening")) == ""
        answer(websocket, "And more")
        assert texts(until(websocket, "listening")) == "Well. Question 3?"
    assert len(events(settings, "bargein.claude_goes_on")) == 1


def wait_for(happened: Callable[[], object]) -> None:
    give_up = time.monotonic() + 10
    while not happened():
        assert time.monotonic() < give_up
        time.sleep(0.01)


@contextmanager
def running(claude: FakeModelClient) -> Iterator[tuple[ClientConnection, Callable[[], None]]]:
    """A page that is connected to the running app, and what stops the app."""
    with socket.create_server((HOST, 0)) as listener:
        address = f"{HOST}:{listener.getsockname()[1]}"
        server = new_server(fake_app(claude))
        thread = threading.Thread(target=server.run, args=([listener],))
        thread.start()

        def stop() -> None:
            server.should_exit = True
            thread.join(timeout=20)
            assert not thread.is_alive()

        try:
            origin = f"http://{address}"
            with connect(f"ws://{address}/ws", origin=origin, close_timeout=1) as page:
                page.recv(timeout=10)
                yield page, stop
        finally:
            stop()


@pytest.mark.parametrize("by", ["page", "app", "user"])
@pytest.mark.parametrize(
    ("claude", "prompts"),
    [
        (lambda: Claude(start_up=60, clean_up=0.3), 0),  # while Claude is starting
        (lambda: Claude(delay=60, clean_up=0.3), 1),  # before the first word
        (lambda: Claude(delay=0.2, clean_up=0.3), 1),  # while the question is arriving
    ],
)
def test_claude_is_stopped_at_once_when_the_interview_is(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    claude: Callable[[], Claude],
    prompts: int,
    by: str,
) -> None:
    fake = claude()
    with running(fake) as (websocket, stop):
        websocket.send(json.dumps({"type": "start", "content": workspace.name}))
        wait_for(lambda: fake.events and len(fake.prompts) == prompts)
        if by == "page":
            websocket.close()
        elif by == "app":
            stop()
        else:
            websocket.send(json.dumps({"type": "finish"}))
            wait_for(lambda: "closing" in fake.events)
            websocket.close()  # which must not break off the closing
        wait_for(lambda: "closed" in fake.events)
        time.sleep(0.1)
        assert fake.events == ["starting", "closing", "closed"]
        assert len(fake.prompts) == prompts
        end = the_interview(settings).end
    assert end and end.reason == ("user" if by == "user" else "closed")
    assert end.left_open  # its question was never complete


def test_a_page_closed_after_an_error_does_not_break_off_the_cleanup(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    claude = Claude(ModelError("Claude did not answer: overloaded"), clean_up=0.5)
    with running(claude) as (websocket, _):
        websocket.send(json.dumps({"type": "start", "content": workspace.name}))
        while json.loads(websocket.recv(timeout=10)).get("state") != "listening":
            pass
        websocket.send(json.dumps({"type": "answer", "text": "Hm", "question": 1}))
        wait_for(lambda: "closing" in claude.events)
        websocket.close()
        wait_for(lambda: events(settings, "interview.end"))
        assert claude.events == ["starting", "closing", "closed"]
        end = the_interview(settings).end
    assert end and (end.reason, end.left_open) == ("closed", None)


def test_an_error_in_the_app_ends_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(*_: object) -> None:
        raise RuntimeError("a bug")

    monkeypatch.setattr(Controller, "take", fail)
    with pytest.raises(RuntimeError, match="a bug"), page(Claude()) as websocket:
        websocket.send_json({"type": "retry"})
        websocket.receive_json()


def test_the_app_stops_properly_while_a_page_is_closing(monkeypatch: pytest.MonkeyPatch) -> None:
    # The connection takes a moment to close, as it can on Windows, and the app stops meanwhile.
    closing = threading.Event()
    lost = WebSocketsSansIOProtocol.connection_lost

    def lose_later(self: WebSocketsSansIOProtocol, error: Exception | None) -> None:
        closing.set()
        self.loop.call_later(0.5, lost, self, error)

    ended: list[bool] = []

    async def stop_writing(_: Regenerator) -> None:
        ended.append(True)

    monkeypatch.setattr(WebSocketsSansIOProtocol, "connection_lost", lose_later)
    monkeypatch.setattr(Regenerator, "stop", stop_writing)
    with running(FakeModelClient({})) as (websocket, stop):
        websocket.close()
        assert closing.wait(timeout=10)
        stop()
    assert ended == [True]  # the last step of the app, which an error before it would skip


def prepare(websocket: WebSocketTestSession, text: str) -> None:
    websocket.send_json({"type": "prepare", "text": text, "question": asked[id(websocket)]})


def test_a_prepared_question_is_there_at_once_if_that_was_the_answer(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    claude = Claude("Partially met", "Met")
    with page(claude) as websocket:
        begin(websocket, workspace)
        prepare(websocket, " My answer")
        wait_for(lambda: events(settings, "speculate.prepared"))
        prepare(websocket, "My answer ")  # it is there already
        assert say(websocket, "My answer") == "Well. Question 2?"
        websocket.send_json({"type": "prepare", "text": "Late", "question": 1})
        assert say(websocket, "Another one") == "Well. Question 3?"
    assert len(claude.prompts) == 3  # no more than without it
    assert "never saw" not in claude.prompts[2][1]
    interview = the_interview(settings)
    assert [text for text, _ in said(interview)] == [
        "Well. Question 1?",
        "My answer",
        "Well. Question 2?",
        "Another one",
        "Well. Question 3?",
    ]
    live = interview.moves[1].live
    assert live and live.grade == "Partially met"
    assert interview.turns[2].started >= interview.turns[1].ended  # not when it was written
    [hit] = events(settings, "speculate.hit")
    assert hit["ready"] and not events(settings, "speculate.miss")


def test_a_prepared_question_is_used_while_claude_still_writes_it(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    pieces: threading.Semaphore,
) -> None:
    claude = Claude("Met")
    with page(claude) as websocket:
        websocket.send_json({"type": "start", "content": workspace.name})
        pieces.release(4)
        until(websocket, "listening")
        prepare(websocket, "My answer")
        pieces.release(2)
        wait_for(lambda: len(claude.prompts) == 2)
        answer(websocket, "My answer")
        until_text(websocket, "Well. ")
        pieces.release(3)
        assert texts(until(websocket, "listening")) == "Question 2?"
    [hit] = events(settings, "speculate.hit")
    assert not hit["ready"] and len(claude.prompts) == 2


def test_a_prepared_question_for_another_answer_is_never_seen(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    pieces: threading.Semaphore,
) -> None:
    claude = Claude("Not met", "Not met", "Met")
    with page(claude) as websocket:
        websocket.send_json({"type": "start", "content": workspace.name})
        pieces.release(4)
        until(websocket, "listening")
        prepare(websocket, "My")
        pieces.release(2)
        wait_for(lambda: len(claude.prompts) == 2)
        prepare(websocket, "My long")  # which stops the first one
        pieces.release(2)
        wait_for(lambda: len(claude.prompts) == 3)
        pieces.release(20)
        wait_for(lambda: events(settings, "speculate.prepared"))
        assert say(websocket, "My long answer") == "Well. Question 4?"
    interview = the_interview(settings)
    assert [text for text, _ in said(interview)] == [
        "Well. Question 1?",
        "My long answer",
        "Well. Question 4?",
    ]
    live = interview.moves[1].live
    assert live and live.grade == "Met"
    assert ["never saw" in prompt for _, prompt in claude.prompts] == [False, False, True, True]
    misses = [miss["reason"] for miss in events(settings, "speculate.miss")]
    assert misses == ["went on", "other answer"]
    assert not events(settings, "speculate.hit")


def test_not_every_pause_costs_a_call(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    claude = Claude()
    with page(claude) as websocket:
        begin(websocket, workspace)
        for count in range(1, 6):
            prepare(websocket, "word " * count)
            needed = min(count, 3)
            wait_for(lambda: len(events(settings, "speculate.prepared")) >= needed)  # noqa: B023
        say(websocket, "All of it")
        assert len(claude.prompts) == 1 + 3 + 1
        prepare(websocket, "The next question has its own")
        wait_for(lambda: len(events(settings, "speculate.prepared")) == 4)


def test_when_preparing_fails_the_user_does_not_notice(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
) -> None:
    claude = Claude(ModelError("no network"), "Met")
    with page(claude) as websocket:
        begin(websocket, workspace)
        prepare(websocket, "My")
        wait_for(lambda: events(settings, "ask.turn.end")[-1]["error"])
        prepare(websocket, "My answer")  # in the same session, so that is not tried
        assert say(websocket, "My answer") == "Well. Question 2?"
    assert claude.events.count("starting") == 2  # a new session, as after any failure
    assert len(claude.prompts) == 3
    assert {miss["reason"] for miss in events(settings, "speculate.miss")} == {"failed"}


@pytest.mark.parametrize("by", ["page", "user"])
def test_ending_the_interview_also_ends_what_is_prepared(
    settings: Settings,  # noqa: F811
    workspace: Path,  # noqa: F811
    by: str,
) -> None:
    claude = Claude()
    with page(claude) as websocket:
        begin(websocket, workspace)
        claude.delay = 60
        prepare(websocket, "My")
        prepare(websocket, "My answer")
        wait_for(lambda: len(claude.prompts) == 2)
        if by == "user":
            websocket.send_json({"type": "finish"})
            until(websocket, "idle")
    wait_for(lambda: "closed" in claude.events)
    assert said(the_interview(settings)) == [("Well. Question 1?", None)]
