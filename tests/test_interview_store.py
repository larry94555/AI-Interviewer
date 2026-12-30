"""The folder of an interview: what is added is read back exactly, also after a crash."""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from interviewer.accuracy import DEFAULT_SNAPSHOT, ScoringSnapshot
from interviewer.config import Settings, load_config
from interviewer.ingest import ContentError, content_hash, ingest, locked_files
from interviewer.interview_store import (
    Interview,
    InterviewError,
    Kind,
    LiveScores,
    create_interview,
    load_interview,
)
from interviewer.logs import setup_logging
from interviewer.model_config import HAIKU, ModelConfig, load_model_config
from interviewer.policy import POLICIES, Move, PolicyRun
from interviewer.tree import TopicTree, TreeError, load_tree, synthetic_tree

START = datetime(2026, 12, 29, 9, 30, 0, 123456, tzinfo=UTC)
# Line ends of all kinds, which must not end a line of the file.
ANSWER = 'It "caches"\r\nthe résumé\u2028in C:\\temp 🙂\x85\n'
MOVES = [Move("A", "A-c1", "breadth floor"), Move("B", "B-c2", "new round")]
LIVE = LiveScores(claim_id="A-c1", grade="Partially met", mastery=13.33, accuracy=41.5)


@pytest.fixture
def settings() -> Settings:
    settings = load_config().settings
    setup_logging(settings)
    return settings


@pytest.fixture
def models(tmp_path: Path) -> ModelConfig:
    return load_model_config(tmp_path)


@pytest.fixture
def workspace(tmp_path: Path, settings: Settings) -> Path:
    """With a topic tree that has been looked over."""
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "synthetic.md").write_text("word\n" * 600, "utf-8")
    workspace = ingest(docs, settings.content_dir).workspace
    with locked_files(workspace) as files:
        made_from = content_hash(files)
    tree = synthetic_tree(1, levels=2)
    save_tree(workspace, tree.model_copy(update={"content_hash": made_from, "needs_review": False}))
    return workspace


@pytest.fixture
def interview(settings: Settings, models: ModelConfig, workspace: Path) -> Interview:
    return create_interview(settings, models, workspace.name, "prompts-1", 30, seed=7)


def save_tree(workspace: Path, tree: TopicTree) -> None:
    (workspace / "topics.json").write_text(tree.model_dump_json(exclude_none=True), "utf-8")


def events(settings: Settings, name: str) -> list[dict[str, Any]]:
    entries = [json.loads(line) for line in settings.log_file.read_text("utf-8").splitlines()]
    return [entry for entry in entries if entry["event"] == name]


def fill(interview: Interview) -> None:
    """Two questions: one answered, and one that is not answered yet."""
    interview.add_move(MOVES[0])
    interview.add_turn("interviewer", "What is it for?", START, START + timedelta(seconds=2))
    interview.add_turn("user", ANSWER, START + timedelta(seconds=3), START + timedelta(seconds=9))
    interview.add_move(MOVES[1], LIVE)
    interview.add_turn("interviewer", "And why?", START, START)


def test_turns_and_moves_are_read_back_exactly(interview: Interview, settings: Settings) -> None:
    fill(interview)
    interview.add_turn("interviewer", "In other words?", START, START, interrupted_at=3)
    again = load_interview(interview.folder)
    assert again.turns == interview.turns
    assert again.moves == interview.moves
    assert (again.info, again.tree) == (interview.info, interview.tree)

    assert [turn.number for turn in again.turns] == [1, 2, 3, 4]
    assert [turn.speaker for turn in again.turns[:3]] == ["interviewer", "user", "interviewer"]
    assert again.turns[1].text == ANSWER
    assert again.turns[1].started == START + timedelta(seconds=3)
    assert [turn.interrupted_at for turn in again.turns] == [None, None, None, 3]
    # Each move names the turn that asks its question.
    assert [(move.number, move.turn) for move in again.moves] == [(1, 1), (2, 3)]
    assert [Move(move.topic_id, move.claim_id, move.reason) for move in again.moves] == MOVES
    assert [move.live for move in again.moves] == [None, LIVE]

    assert len(events(settings, "interview.saved")) == 6
    log = settings.log_file.read_text("utf-8")
    assert "caches" not in log and "What is it for?" not in log


def test_the_folder_holds_what_the_interview_ran_with(
    interview: Interview, settings: Settings, workspace: Path
) -> None:
    assert sorted(file.name for file in interview.folder.iterdir()) == [
        "interview.json",
        "policy.jsonl",
        "topics.json",
        "transcript.jsonl",
    ]
    assert interview.folder.parent == settings.data_dir / "interviews"
    info = interview.info
    assert interview.folder.name.endswith(f"-{workspace.name}")
    assert (info.content, info.prompts, info.seed) == (workspace.name, "prompts-1", 7)
    assert info.models == {"interviewer": HAIKU}
    assert info.versions.keys() == {"interviewer", "claude-agent-sdk", "python"}
    assert ScoringSnapshot(**info.snapshot.model_dump()) == DEFAULT_SNAPSHOT
    assert [event["seed"] for event in events(settings, "interview.created")] == [7]


def test_the_policy_gives_the_same_moves_again(interview: Interview) -> None:
    def run(interview: Interview) -> PolicyRun:
        info = interview.info
        snapshot = ScoringSnapshot(**info.snapshot.model_dump())
        policy = POLICIES[info.policy]
        return PolicyRun(policy, interview.tree, info.seed, info.expected_questions, snapshot)

    first = run(interview)
    for _ in range(12):
        assert first.move
        interview.add_move(first.move)
        interview.add_turn("interviewer", "Why?", START, START)
        first.answer("Met")
    loaded = load_interview(interview.folder)
    again = run(loaded)
    for saved in loaded.moves:
        assert again.move == Move(saved.topic_id, saved.claim_id, saved.reason)
        again.answer("Met")


def test_the_tree_stays_as_it_was_at_the_start(interview: Interview, workspace: Path) -> None:
    tree = load_tree(workspace / "topics.json")
    assert tree.level_shares is None
    # The default shares are written out, because the default can change.
    assert interview.tree == tree.model_copy(update={"level_shares": (80, 20)})
    (workspace / "topics.json").unlink()
    assert load_interview(interview.folder).tree == interview.tree


def test_each_interview_has_a_seed_of_its_own(
    settings: Settings, models: ModelConfig, workspace: Path
) -> None:
    first = create_interview(settings, models, workspace.name, "p", 30)
    first.folder.rename(first.folder.with_name("first"))  # else both can have the same second
    second = create_interview(settings, models, workspace.name, "p", 30)
    assert first.info.seed != second.info.seed


def test_what_is_saved_survives_a_crash(interview: Interview) -> None:
    """The process is ended at once, without any of what Python does at its end."""
    code = f"""
import os
from datetime import UTC, datetime
from pathlib import Path
from interviewer.interview_store import load_interview
from interviewer.policy import Move

interview = load_interview(Path({str(interview.folder)!r}))
interview.add_move(Move("A", "A-c1", "breadth floor"))
now = datetime.now(UTC)
interview.add_turn("interviewer", "What is it for?", now, now)
os._exit(9)
"""
    assert subprocess.run([sys.executable, "-c", code]).returncode == 9
    again = load_interview(interview.folder)
    assert [turn.text for turn in again.turns] == ["What is it for?"]
    assert [move.claim_id for move in again.moves] == ["A-c1"]


def test_a_crash_at_any_byte_of_a_line_loses_only_that_line(
    interview: Interview, settings: Settings, tmp_path: Path
) -> None:
    fill(interview)
    data = (interview.folder / "transcript.jsonl").read_bytes()
    moves = (interview.folder / "policy.jsonl").read_bytes()
    first, second = data.index(b"\n") + 1, data.index(b"\n", data.index(b"\n") + 1) + 1
    for cut in range(first, second):
        folder = tmp_path / "cut"
        shutil.copytree(interview.folder, folder)
        (folder / "transcript.jsonl").write_bytes(data[:cut])
        (folder / "policy.jsonl").write_bytes(moves[: moves.index(b"\n") + 1])  # as it was then
        cut_short = load_interview(folder)
        assert cut_short.turns == interview.turns[:1]
        # The interview can go on, and the rest of the broken line is gone.
        cut_short.add_turn("user", "Again", START, START)
        assert [turn.text for turn in load_interview(folder).turns] == ["What is it for?", "Again"]
        shutil.rmtree(folder)
    # Not for the cut at the end of the first line, which leaves nothing unfinished.
    assert len(events(settings, "interview.unfinished_line")) == second - first - 1


def test_after_a_failed_save_the_next_one_is_right(
    interview: Interview, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(interview)

    def full(_: int) -> None:
        raise OSError(28, "No space left on device")

    path_open = Path.open

    def open_to_read(file: Path, mode: str = "r", *rest: Any, **named: Any) -> Any:
        if mode not in ("r", "rb"):
            full(0)
        return path_open(file, mode, *rest, **named)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", full)
        with pytest.raises(InterviewError, match="cannot write .*No space left"):
            interview.add_turn("user", "A long answer that is not saved", START, START)
        # Such as while a virus scanner has the file open: the line from before is still in it.
        patch.setattr(Path, "open", open_to_read)
        with pytest.raises(InterviewError, match="No space left"):
            interview.add_turn("user", "Nor this one", START, START)
    assert len(interview.turns) == 3
    assert len(events(settings, "interview.save_failed")) == 2

    interview.add_turn("user", "Short", START, START)
    assert load_interview(interview.folder).turns == interview.turns
    assert [turn.text for turn in interview.turns][-2:] == ["And why?", "Short"]


def test_a_save_that_failed_in_one_file_does_not_count_in_the_other(
    interview: Interview, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex's example: a complete line stays in the file although its save failed."""

    def failing(save: Callable[[], object], file: str) -> None:
        with monkeypatch.context() as patch:
            patch.setattr(os, "fsync", lambda _: (_ for _ in ()).throw(OSError(5, "I/O error")))
            with pytest.raises(InterviewError, match="I/O error"):
                save()
        assert (interview.folder / file).read_bytes().endswith(b"}\n")

    failing(lambda: interview.add_move(MOVES[0]), "policy.jsonl")
    interview.add_turn("user", "Hello", START, START)
    again = load_interview(interview.folder)
    assert (len(again.turns), again.moves) == (1, ())

    failing(lambda: interview.add_turn("user", "Lost", START, START), "transcript.jsonl")
    assert interview.add_move(MOVES[0]).turn == 2
    again = load_interview(interview.folder)
    assert [turn.text for turn in again.turns] == ["Hello"]
    assert again.pending_move == interview.pending_move == again.moves[0]


def test_an_interview_that_is_open_twice_loses_nothing(
    interview: Interview, settings: Settings
) -> None:
    fill(interview)
    other = load_interview(interview.folder)
    interview.add_turn("user", "From the first", START, START)
    for add in (
        lambda: other.add_turn("user", "From the second", START, START),
        lambda: other.add_move(Move("C", "C-c1", "new round")),  # its turn would be wrong
    ):
        with pytest.raises(InterviewError, match="changed somewhere else"):
            add()
    assert len(events(settings, "interview.save_refused")) == 2
    interview.add_turn("interviewer", "I see.", START, START)  # the first goes on
    again = load_interview(interview.folder)
    assert (again.turns, again.moves) == (interview.turns, interview.moves)
    assert [turn.text for turn in again.turns][-2:] == ["From the first", "I see."]


def test_a_line_that_failed_here_but_was_read_elsewhere_is_kept(
    interview: Interview, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The line can be complete although the disk reported an error."""
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", lambda _: (_ for _ in ()).throw(OSError(5, "I/O error")))
        with pytest.raises(InterviewError, match="I/O error"):
            interview.add_turn("user", "Failed", START, START)
    other = load_interview(interview.folder)
    other.add_turn("user", "Next", START, START)
    with pytest.raises(InterviewError, match="changed somewhere else"):
        interview.add_turn("user", "Again", START, START)
    assert [turn.text for turn in load_interview(interview.folder).turns] == ["Failed", "Next"]


def test_after_a_crash_before_the_question_the_move_is_still_to_be_asked(
    interview: Interview,
) -> None:
    fill(interview)
    assert interview.pending_move is None
    interview.add_move(Move("C", "C-c1", "new round"))
    again = load_interview(interview.folder)  # the app ended here
    assert again.pending_move == again.moves[-1]
    with pytest.raises(ValueError, match="question of the last move"):
        again.add_move(Move("A", "A-c2", "new round"))
    with pytest.raises(ValueError, match="before the answer"):
        again.add_turn("user", "Hm", START, START)

    asked = again.add_turn("interviewer", "What about C?", START, START)
    assert again.pending_move is None
    again.add_turn("user", "This", START, START)
    again.add_move(Move("A", "A-c2", "new round"))
    again.add_turn("interviewer", "And A?", START, START)
    moves = load_interview(interview.folder).moves
    assert [(move.claim_id, move.turn) for move in moves[2:]] == [
        ("C-c1", asked.number),
        ("A-c2", 6),
    ]


def test_the_end_says_whether_the_last_claim_was_left_open(interview: Interview) -> None:
    def ask(claim: str) -> None:
        interview.add_move(Move("A", claim, "new round"))
        interview.add_turn("interviewer", "Why?", START, START)

    assert interview.left_open is None  # nothing was asked
    interview.add_move(MOVES[0])
    assert interview.left_open == "A-c1"  # its question is not saved
    interview.add_turn("interviewer", "Why?", START, START)
    assert interview.left_open == "A-c1"
    interview.add_turn("interviewer", "Take your time.", START, START, kind="Silence prompt")
    assert interview.left_open == "A-c1"
    interview.add_turn("app", "", START, START, kind="No answer")
    assert interview.left_open is None  # the silence was waited out
    interview.add_turn("interviewer", "In other words?", START, START, kind="Rephrase")
    assert interview.left_open is None
    ask("A-c2")
    interview.add_turn("user", "Because", START, START)
    assert interview.left_open is None
    ask("A-c3")

    assert load_interview(interview.folder).end is None
    end = interview.finish("user")
    assert (end.reason, end.left_open) == ("user", "A-c3")
    again = load_interview(interview.folder)
    assert again.end == end
    assert [turn.kind for turn in again.turns[1:4]] == ["Silence prompt", "No answer", "Rephrase"]
    for add in (lambda: again.finish("time"), lambda: ask("A-c4")):
        with pytest.raises(ValueError, match="the interview is over"):
            add()
    (interview.folder / "end.json").write_text("{}", "utf-8")
    with pytest.raises(InterviewError, match="does not say how the interview ended"):
        load_interview(interview.folder)


def test_a_grade_is_saved_with_the_next_move_or_with_the_end_but_not_twice(
    interview: Interview, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex's example."""
    fill(interview)
    later = LIVE.model_copy(update={"claim_id": "B-c2"})
    interview.add_turn("user", "Because", START, START)
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", lambda _: (_ for _ in ()).throw(OSError(5, "I/O error")))
        with pytest.raises(InterviewError, match="I/O error"):
            interview.add_move(Move("C", "C-c1", "new round"), later)
    other = interview.folder.with_name("other")
    shutil.copytree(interview.folder, other)
    interview.finish("user", later)  # its move is not saved, so the grade would be lost
    assert load_interview(interview.folder).end == interview.end
    assert interview.end and interview.end.live == later

    (other / "policy.jsonl").write_bytes((interview.folder / "policy.jsonl").read_bytes())
    again = load_interview(other)
    again.add_move(Move("C", "C-c1", "new round"), later)
    assert again.finish("user", later).live is None
    assert [move.live for move in load_interview(other).moves] == [None, LIVE, later]


def test_an_interview_from_before_the_live_scores_can_still_be_read(interview: Interview) -> None:
    fill(interview)
    interview.finish("user", LIVE.model_copy(update={"claim_id": "B-c2"}))
    assert interview.end and interview.end.live
    assert load_interview(interview.folder).end == interview.end
    for name, saved in {"policy.jsonl": interview.moves, "end.json": [interview.end]}.items():
        old = "".join(entry.model_dump_json(exclude={"live"}) + "\n" for entry in saved if entry)
        assert "live" not in old
        (interview.folder / name).write_bytes(old.encode())
    again = load_interview(interview.folder)
    assert [move.live for move in again.moves] == [None, None]
    assert again.end and (again.end.reason, again.end.live) == ("user", None)


def test_an_interrupted_question_was_not_asked(interview: Interview) -> None:
    interview.add_move(MOVES[0])
    interview.add_turn("interviewer", "Why", START, START, interrupted_at=3)
    for same in (interview, load_interview(interview.folder)):
        assert (same.pending_move, same.left_open) == (same.moves[0], "A-c1")
        with pytest.raises(ValueError, match="question of the last move"):
            same.add_move(MOVES[1])
        with pytest.raises(ValueError, match="before the answer"):
            same.add_turn("user", "Because", START, START)
        with pytest.raises(ValueError, match="before the answer"):
            same.add_turn("app", "", START, START, kind="No answer")

    again = load_interview(interview.folder)
    again.add_turn("interviewer", "Why?", START, START)  # asked again
    for same in (again, load_interview(interview.folder)):
        assert (same.pending_move, same.left_open) == (None, "A-c1")
    again.add_turn("user", "Because", START, START)
    assert again.left_open is None
    assert again.add_move(MOVES[1]).turn == 4


@pytest.mark.parametrize("kind", ["Silence prompt", "Follow up", "Rephrase"])
def test_only_a_first_question_asks_the_move(interview: Interview, kind: Kind) -> None:
    interview.add_move(MOVES[0])
    interview.add_turn("interviewer", "And?", START, START, kind=kind)
    assert interview.pending_move == interview.moves[0]
    interview.add_turn("interviewer", "Why?", START, START)
    assert interview.pending_move is None


def test_an_interview_that_was_ended_elsewhere_stays_as_it_is(interview: Interview) -> None:
    fill(interview)
    other = load_interview(interview.folder)
    end = interview.finish("user")
    for change in (
        lambda: other.add_turn("user", "More", START, START),
        lambda: other.add_move(MOVES[0]),
        lambda: other.finish("time"),
    ):
        with pytest.raises(InterviewError, match="was ended somewhere else"):
            change()
    again = load_interview(interview.folder)
    assert (again.end, again.turns) == (end, interview.turns)


def test_one_that_is_behind_cannot_end_an_interview(interview: Interview) -> None:
    fill(interview)
    other = load_interview(interview.folder)
    interview.add_turn("user", "From the first", START, START)
    with pytest.raises(InterviewError, match="changed somewhere else"):
        other.finish("user")
    assert load_interview(interview.folder).end is None


def test_the_end_agrees_with_the_files_after_a_failed_save(
    interview: Interview, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex's example: the complete line of the answer stays in the file, but its save failed."""
    interview.add_move(MOVES[0])
    interview.add_turn("interviewer", "Why?", START, START)
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", lambda _: (_ for _ in ()).throw(OSError(5, "I/O error")))
        with pytest.raises(InterviewError, match="I/O error"):
            interview.add_turn("user", "Lost", START, START)
    end = interview.finish("user")
    again = load_interview(interview.folder)
    assert end.left_open == again.left_open == "A-c1"
    assert len(again.turns) == 1


def test_an_end_that_cannot_be_saved_is_explained(
    interview: Interview, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "replace", full)
    with pytest.raises(InterviewError, match="cannot write .*end.json: No space left"):
        interview.finish("user")
    assert interview.end is None


def test_another_margin_is_saved_and_has_no_calibration(
    settings: Settings, models: ModelConfig, workspace: Path
) -> None:
    changed = replace(settings, accuracy_margin=5)
    snapshot = create_interview(changed, models, workspace.name, "p", 30).info.snapshot
    assert (snapshot.delta, snapshot.calibration) == (5, "none")


def test_a_lock_that_cannot_be_taken_is_explained(interview: Interview) -> None:
    (interview.folder.parent / "saving.lock").mkdir()
    with pytest.raises(InterviewError, match="cannot lock"):
        interview.add_turn("user", "Hi", START, START)
    assert interview.turns == ()


def test_an_interruption_after_the_end_of_the_text_is_refused(interview: Interview) -> None:
    with pytest.raises(ValueError, match="after the end of the text"):
        interview.add_turn("interviewer", "Why?", START, START, interrupted_at=5)
    assert interview.turns == ()


@pytest.mark.parametrize(
    ("file", "change", "message"),
    [
        ("transcript.jsonl", lambda data: b"{}\n" + data, "line 1 is damaged"),
        ("transcript.jsonl", lambda data: data + data, "line 4 has the number 1"),
        ("transcript.jsonl", lambda data: data.split(b"\n")[0] + b"\n", "log names are missing"),
        ("policy.jsonl", lambda data: data.split(b"\n", 1)[1], "line 1 has the number 2"),
        ("policy.jsonl", None, "cannot read it"),
        ("interview.json", None, "cannot read it"),
        ("interview.json", lambda data: data[:-10], "does not describe an interview"),
        ("interview.json", lambda data: data.replace(b'"rule"', b'"x"'), "snapshot.rule"),
    ],
)
def test_a_damaged_interview_is_refused(
    interview: Interview, settings: Settings, file: str, change: Any, message: str
) -> None:
    fill(interview)
    path = interview.folder / file
    if change:
        path.write_bytes(change(path.read_bytes()))
    else:
        path.unlink()
    with pytest.raises(InterviewError, match=message) as error:
        load_interview(interview.folder)
    assert str(path) in str(error.value)
    assert len(events(settings, "interview.load_failed")) == 1


def test_a_tree_that_is_not_ready_is_refused(
    settings: Settings, models: ModelConfig, workspace: Path
) -> None:
    def refused(kind: type[Exception], message: str) -> None:
        with pytest.raises(kind, match=message):
            create_interview(settings, models, workspace.name, "p", 30)
        assert not settings.interviews_dir.exists()

    tree = load_tree(workspace / "topics.json")
    save_tree(workspace, tree.model_copy(update={"needs_review": True}))
    refused(TreeError, "still to be looked over")
    save_tree(workspace, tree.model_copy(update={"topics": tree.topics[:2]}))
    refused(TreeError, "must be corrected first:\n  level 1: 2 topics")
    save_tree(workspace, tree.model_copy(update={"content_hash": "other"}))
    refused(TreeError, "not made from the content as it is now")
    save_tree(workspace, tree)
    (workspace / "source" / "files" / "synthetic.md").write_text("changed", "utf-8")
    refused(ContentError, "a file in it was changed")


def test_a_folder_that_cannot_be_made_is_explained(
    settings: Settings, models: ModelConfig, workspace: Path
) -> None:
    settings.interviews_dir.write_text("a file in its place", "utf-8")
    with pytest.raises(InterviewError, match="cannot make"):
        create_interview(settings, models, workspace.name, "p", 30)
    assert len(events(settings, "interview.create_failed")) == 1
