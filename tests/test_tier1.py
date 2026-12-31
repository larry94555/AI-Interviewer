"""Answers of a made up candidate whose knowledge is known, checked before they are used."""

import asyncio
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, ScriptedAnswer
from test_ask import SOURCES, TREE, make_workspace, settings  # noqa: F401

from interviewer import cli
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.model import ModelError
from interviewer.simulate import PROFILES, simulate
from interviewer.tier1 import ROLE, TRIES, Assignment, ControlledAnswer, assign, open_answerer

ALL = 10_000  # more claims than the tree has
QUESTION: ScriptedAnswer = ["Hello! ", "Why is there a cache?"]


def text(answer: str) -> dict[str, Any]:
    return {"answer": answer}


def reads(
    reads_as: str, why: str = "Because of the words.", question: str = "fair"
) -> dict[str, Any]:
    return {"why": why, "question": question, "reads_as": reads_as}


def claude(*script: ScriptedAnswer, questions: int = 1) -> FakeModelClient:
    """The answers and their checks are from one role, so they take turns in its script."""
    return FakeModelClient({"interviewer": [QUESTION] * questions, ROLE: script})


def answer(client: FakeModelClient, assignment: Assignment) -> ControlledAnswer:
    async def run() -> ControlledAnswer:
        async with open_answerer(client, TREE, SOURCES) as answerer:
            return await answerer.answer(assignment)

    return asyncio.run(run())


def assigned(kind: str) -> Assignment:
    return next(a for a in assign(TREE, "uniform_partial", 1, ALL) if a.kind == kind)


def logged(settings: Settings) -> list[dict[str, Any]]:  # noqa: F811
    lines = map(json.loads, settings.log_file.read_text("utf-8").splitlines())
    return [line for line in lines if line["event"].startswith("tier1.")]


@pytest.mark.parametrize("profile", PROFILES)
def test_how_a_claim_is_answered_follows_from_what_the_candidate_knows(profile: str) -> None:
    (candidate,) = simulate(TREE, profile, 1, 3)
    assignments = assign(TREE, profile, 3, ALL)
    assert {a.claim.id: a.truth for a in assignments} == candidate.truth
    for a in assignments:
        assert a.evaded == (candidate.grades[a.claim.id] == "Not answered")
        if a.evaded:
            assert a.kind == "does not know"
        elif a.truth == "Met":
            assert a.kind == "correct"
        elif a.truth == "Partially met":
            assert a.kind == "partly correct"
        else:
            assert a.kind in ("does not know", "misconception")


def test_wrong_answers_are_of_both_kinds_but_the_misconception_prone_never_say_so() -> None:
    kinds = Counter(a.kind for a in assign(TREE, "core_only", 1, ALL) if a.truth == "Not met")
    assert min(kinds["does not know"], kinds["misconception"]) > kinds.total() / 3
    kinds = Counter(a.kind for a in assign(TREE, "misconception_prone", 1, ALL))
    assert kinds.keys() == {"correct", "misconception"}


def test_a_skipped_claim_is_told_apart_from_one_that_is_not_known() -> None:
    same = [
        a
        for a in assign(TREE, "evasive", 1, ALL)
        if (a.truth, a.kind) == ("Not met", "does not know")
    ]
    assert {a.evaded for a in same} == {True, False}


def test_the_seed_picks_the_same_claims_for_every_profile() -> None:
    def ids(profile: str, seed: int) -> list[str]:
        return [a.claim.id for a in assign(TREE, profile, seed, 10)]

    assert len(set(ids("random", 1))) == 10
    assert ids("random", 1) == ids("core_only", 1) != ids("random", 2)
    in_order = [claim.id for _, topic in TREE.walk() for claim in topic.claims]
    assert ids("random", 1) == sorted(ids("random", 1), key=in_order.index)
    assert assign(TREE, "random", 1, 10) == assign(TREE, "random", 1, 10)


def test_an_answer_is_checked_by_a_reader_who_is_not_told_the_kind(
    settings: Settings,  # noqa: F811
) -> None:
    given = assigned("partly correct")
    client = claude(text("It saves time."), reads("partly correct"))
    result = answer(client, given)
    assert result == ControlledAnswer(given, "Hello! Why is there a cache?", "It saves time.", ())
    assert result.matches

    (_, asked), (_, write), (_, check) = client.prompts
    for prompt in (asked, write, check):
        assert given.claim.text in prompt and SOURCES[given.claim.id] in prompt
    assert "How this person answers. Partly correct:" in write
    assert "It saves time." in check
    assert "partly" not in check.casefold()
    assert len(set(client.system_prompts)) == 3  # each in a session of its own

    (line,) = logged(settings)
    assert (line["event"], line["level"]) == ("tier1.answer", "INFO")
    assert (line["claim"], line["kind"]) == (given.claim.id, "partly correct")
    assert (line["refused"], line["matches"]) == (0, True)
    assert "saves" not in settings.log_file.read_text("utf-8")


def test_an_answer_that_reads_as_something_else_is_written_again(
    settings: Settings,  # noqa: F811
) -> None:
    client = claude(
        text("It saves time."),
        reads("partly correct", "The time is right."),
        text("It saves disk space."),
        reads("misconception"),
    )
    result = answer(client, assigned("misconception"))
    assert result.matches
    assert (result.answer, result.refused) == (
        "It saves disk space.",
        ("the answer reads as partly correct",),
    )
    again = client.prompts[3][1]
    assert "'partly correct'" in again and "The time is right." in again
    assert "Misconception:" in again

    failed, done = logged(settings)
    assert (failed["event"], failed["level"]) == ("tier1.check_failed", "WARNING")
    assert (failed["kind"], failed["reads_as"]) == ("misconception", "partly correct")
    assert (done["refused"], done["matches"]) == (1, True)


@pytest.mark.parametrize("problem", ["gives it away", "does not test it"])
def test_a_question_that_is_not_fair_is_asked_again(
    settings: Settings,  # noqa: F811
    problem: str,
) -> None:
    leak = "A cache saves time, doesn't it?"
    script = [text("Yes, it saves time."), reads("correct", question=problem)]
    script += [text("It keeps old results."), reads("correct")]
    client = FakeModelClient({"interviewer": [[leak], QUESTION], ROLE: script})
    given = assigned("correct")
    result = answer(client, given)
    assert result == ControlledAnswer(
        given,
        "Hello! Why is there a cache?",
        "It keeps old results.",
        (f"the question {problem}",),
    )
    assert result.matches
    first, _, _, again, write, check = (prompt for _, prompt in client.prompts)
    assert "cannot be used" not in first
    assert "This question cannot be used" in again and leak in again
    for prompt in (write, check):  # nothing of the refused question is left
        assert "Why is there a cache?" in prompt and leak not in prompt
    assert logged(settings)[0]["question"] == problem


def test_an_answer_that_only_repeats_the_question_is_not_taken_for_knowledge(
    settings: Settings,  # noqa: F811
) -> None:
    script = [text("Yes, it saves time."), reads("unclear", "It only agrees with the question.")]
    script += [text("It keeps old results."), reads("correct")]
    client = claude(*script)
    result = answer(client, assigned("correct"))
    assert (result.answer, result.matches) == ("It keeps old results.", True)
    writer, checker = client.system_prompts[1:]
    assert "not repeat it or agree" in writer
    assert "only repeats the question or agrees with it" in checker
    assert "What only the question says is not the person's knowledge" in checker


def test_a_claim_is_dropped_after_a_few_wrong_answers(settings: Settings) -> None:  # noqa: F811
    script = [text("Hm."), reads("unclear")] * TRIES
    result = answer(claude(*script), assigned("correct"))
    assert not result.matches
    assert result.refused == ("the answer reads as unclear",) * TRIES
    assert [line["event"] for line in logged(settings)] == ["tier1.check_failed"] * TRIES + [
        "tier1.answer"
    ]


def test_an_empty_answer_never_gets_to_the_check(settings: Settings) -> None:  # noqa: F811
    client = claude(text(" "), text("No idea."), reads("does not know"))
    assert answer(client, assigned("does not know")).answer == "No idea."
    with pytest.raises(ModelError, match="no usable answer"):
        answer(claude(*[text("")] * 3), assigned("does not know"))
    last = logged(settings)[-1]
    assert (last["level"], last["matches"]) == ("ERROR", None)


def harness_answers(
    workspace: Path, client: FakeModelClient, monkeypatch: pytest.MonkeyPatch, *options: str
) -> int:
    monkeypatch.setattr(cli, "AgentSdkClient", lambda models: client)
    return main(["harness", "answers", str(workspace), "--profile", "core_only", *options])


def test_the_command_prints_each_answer_with_its_outcome_and_check(
    settings: Settings,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace, tree = make_workspace(settings, tmp_path, "word\n" * 600)
    first, second, third = assign(tree, "core_only", 1, 3)
    wrong = "unclear"
    script = [text("One."), reads(first.kind)]
    script += [text("Bad."), reads(wrong), text("Two."), reads(second.kind)]
    script += [text("Three."), reads(wrong)] * TRIES
    client = claude(*script, questions=3)
    assert harness_answers(workspace, client, monkeypatch, "--claims", "3") == 0
    shown = capsys.readouterr().out
    assert "Claims: 3 of " in shown
    assert (
        f"1. Claim {first.claim.id}: {first.claim.text}\n"
        f"   Truly: {first.truth}. To answer: {first.kind}\n"
        "   Question: Hello! Why is there a cache?\n"
        "   Answer: One.\n"
        "   Check: OK\n"
    ) in shown
    assert "Answer: Two.\n   Refused: the answer reads as unclear\n   Check: OK\n" in shown
    assert "the answer reads as unclear\n   Check: DROPPED\n" in shown
    assert "Answers that can be used: 2 of 3\n" in shown
    assert "Right only after another try: 1, dropped: 1\n" in shown


def test_the_command_refuses_a_tree_with_problems_before_any_call(
    settings: Settings,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace, _ = make_workspace(settings, tmp_path, "too short\n")
    client = claude()
    assert harness_answers(workspace, client, monkeypatch) == 1
    assert client.prompts == []
    assert "must be corrected first:" in capsys.readouterr().err
