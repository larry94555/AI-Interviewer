"""Each role's model against the next stronger one, with a stand-in for Claude."""

import json
import re
import sys
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, FakeModelSession, ScriptedAnswer
from test_ask import TREE, make_workspace, settings  # noqa: F401
from test_reference import Claude as Tier1
from test_topic_build import Modeler
from test_topic_build import workspace as docs  # noqa: F401

from interviewer import cli, role_check
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.locks import one_at_a_time
from interviewer.model import ModelError, Reply, UnusableAnswer
from interviewer.model_config import HAIKU, SONNET, ModelConfig, load_model_config
from interviewer.role_answers import PROFILE
from interviewer.role_check import CHECKED_ROLES, ENOUGH, Result, choose, with_candidates
from interviewer.tier1 import RIGHT_GRADE, assign

OPUS = "claude-opus-5-6"
USAGE = Counter(
    input_tokens=400,
    cache_creation_input_tokens=100,
    cache_read_input_tokens=1000,
    output_tokens=30,
)


class Session(FakeModelSession):
    no_form = False  # fails as the Agent SDK does when Claude never keeps to the form

    async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        if self.no_form:
            raise UnusableAnswer("not in the form", USAGE)
        async for item in super().send(prompt):
            yield replace(item, usage=USAGE) if isinstance(item, Reply) else item


class Claude(FakeModelClient):
    """Does the work of each role; ``bad`` models do it badly in the role that is checked."""

    def __init__(self, *bad: str, models: ModelConfig, fails: str = "") -> None:
        super().__init__({})
        self.bad = bad
        self.fails = fails
        self.no_form = ""  # the model that fails so as a grader
        self.models = models
        self.tier1 = Tier1()
        self.modeler = Modeler()
        self.made: list[str] = []  # the role of each call for the answers to grade
        self.asked: list[tuple[str, str]] = []  # (role, prompt) of the work that is compared

    @asynccontextmanager
    async def open_session(
        self,
        role: str,
        system_prompt: str,
        schema: dict[str, Any] | None = None,
        read_folder: Path | None = None,
        before_call: Callable[[bool], Awaitable[object]] | None = None,
    ) -> AsyncIterator[FakeModelSession]:
        self.models.model_for(role)  # as the real client does
        session = Session(self, role, structured=schema is not None)
        session.lookups = 1 if role.startswith("topic_modeler") else 0
        session.before_call = before_call
        session.no_form = role == f"grader ({self.no_form})"
        yield session

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        name, _, model = role.rstrip(")").partition(" (")
        bad = model in self.bad
        if name in ("topic_modeler", "chunk_summarizer"):
            answer = self.modeler.next_answer(name, prompt)
            if model:
                self.asked.append((role, prompt))
            return {} if bad else answer
        if name == "tier1_answerer" or "The interview starts now" in prompt:
            self.made.append(role)
            return self.tier1.next_answer(name, prompt)
        assert model, f"{role} is checked, so nothing may depend on it"
        self.asked.append((role, prompt))
        if model == self.fails:
            raise ModelError("Claude is gone")
        if bad:
            return {} if name == "grader" else ["No first line"]
        if name == "grader":
            return self.tier1.next_answer(name, prompt)
        (kind,) = re.findall(r"My answer is (.+)\.", prompt)
        grade = next(right for name, right in RIGHT_GRADE.items() if name == kind)
        return [f"{grade}\n", "I see. Why so?"]


Check = Callable[..., tuple[int, Claude]]


@pytest.fixture
def few_will_do(monkeypatch: pytest.MonkeyPatch) -> None:
    """Else the tests would need more answers for a model to be chosen."""
    monkeypatch.setattr(role_check, "MIN_ANSWERS", 1)


@pytest.fixture
def check(monkeypatch: pytest.MonkeyPatch) -> Check:
    def check(
        workspace: Path,
        *options: str,
        bad: tuple[str, ...] = (),
        fails: str = "",
        no_form: str = "",
    ) -> Any:
        made: list[Claude] = []

        def client(models: ModelConfig) -> Claude:
            made.append(Claude(*bad, models=models, fails=fails))
            made[-1].no_form = no_form
            return made[-1]

        monkeypatch.setattr(cli, "AgentSdkClient", client)
        return main(["harness", "models", str(workspace), *options]), made[-1]

    return check


@pytest.fixture
def content(settings: Settings, tmp_path: Path) -> Path:  # noqa: F811
    return make_workspace(settings, tmp_path, "word\n" * 600)[0]


@pytest.mark.usefixtures("few_will_do")
@pytest.mark.parametrize(
    ("role", "own", "stronger"), [("grader", SONNET, OPUS), ("interviewer", HAIKU, SONNET)]
)
def test_both_models_grade_the_same_answers(
    content: Path,
    check: Check,
    capsys: pytest.CaptureFixture[str],
    role: str,
    own: str,
    stronger: str,
) -> None:
    options = ("--role", role, "--claims", "4")
    # At first with a model of its own that does not work at all: the check must still go on. A
    # model that gives no usable answer counts as wrong.
    code, client = check(content, *options, bad=(own,))
    assert code == 0 and client.tier1.graded == (4 if role == "grader" else 0)
    assert set(client.made) == {f"interviewer ({OPUS})", "tier1_answerer"}
    shown = capsys.readouterr().out
    assert "Answers to grade: 4 of 4\n" in shown
    again = 8 if role == "grader" else 4  # 3 tries in all, or 2
    assert re.search(rf"^{own} +0 of 4 \(0.0%\) +{again} +{again + 4} ", shown, re.MULTILINE)
    assert f"Chosen: {stronger}, because {own} falls short\n" in shown

    # The answers are there now.
    code, client = check(content, *options)
    assert code == 0 and not client.made
    prompts = {
        model: [
            re.findall(r"My answer is .+", prompt)
            for name, prompt in client.asked
            if name == f"{role} ({model})"
        ]
        for model in (own, stronger)
    }
    assert len(prompts[own]) == 4 and prompts[own] == prompts[stronger]
    assert len(client.asked) == 8
    shown = capsys.readouterr().out
    for model in (own, stronger):
        assert re.search(
            rf"^{model} +4 of 4 \(100.0%\) +0 +4 +2,000 +4,000 +120$", shown, re.MULTILINE
        )
    assert f"Chosen: {own}, because the cheaper one is good enough\n" in shown

    assert check(content, *options, bad=(own, stronger))[0] == 0
    shown = capsys.readouterr().out
    assert "Not settled: no model that was tried is good enough" in shown
    assert "Chosen" not in shown and "The best" not in shown


@pytest.mark.usefixtures("few_will_do")
def test_a_better_model_that_falls_short_is_not_chosen(
    content: Path, check: Check, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(ENOUGH, "grader", 1.01)
    assert check(content, "--role", "grader", "--claims", "4", bad=(SONNET,))[0] == 0
    shown = capsys.readouterr().out
    assert "Not settled" in shown and "Chosen" not in shown
    assert f"The best for further tests, but not as a default: {OPUS}\n" in shown


@pytest.mark.parametrize(
    ("asked", "left_out", "settled"),
    [(30, 29, False), (30, 7, False), (30, 6, True), (20, 0, True), (19, 0, False), (3, 0, False)],
)
def test_too_few_answers_settle_nothing(
    content: Path,
    check: Check,
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    asked: int,
    left_out: int,
    settled: bool,
) -> None:
    lost = tuple(a.claim.id for a in assign(TREE, PROFILE, 1, asked)[:left_out])
    monkeypatch.setattr(sys.modules[__name__], "Tier1", partial(Tier1, unclear=lost))
    assert check(content, "--role", "grader", "--claims", str(asked))[0] == 0
    shown = capsys.readouterr().out
    used = asked - left_out
    assert shown.count(f" {used} of {used} (100.0%)") == 2  # the table is there in any case
    assert (f"Chosen: {SONNET}" in shown) == settled
    message = f"Not settled: {used} usable answers of {asked} are too few."
    assert (message in shown) == (not settled)
    line = settings.log_file.read_text("utf-8").splitlines()[-1]
    assert json.loads(line)["enough_answers"] is settled


def test_calls_that_fail_count_with_their_tokens(
    content: Path, check: Check, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check(content, "--role", "grader", "--claims", "4", no_form=SONNET)[0] == 0
    row = rf"^{SONNET} +0 of 4 \(0.0%\) +8 +12 +6,000 +12,000 +360$"  # each asked 3 times
    shown = capsys.readouterr().out
    assert re.search(row, shown, re.MULTILINE), shown


def test_answers_that_cannot_be_used_are_counted_and_kept(
    content: Path, check: Check, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dropped, none, *_ = [a.claim.id for a in assign(TREE, PROFILE, 1, 4)]

    class Some(Tier1):
        def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
            if role == "tier1_answerer" and f"Statement {none}\n" in prompt:
                self.last_bad = True
            elif not prompt.startswith("That answer cannot be used:"):
                self.last_bad = False
            return {} if self.last_bad else super().next_answer(role, prompt)

    monkeypatch.setattr(sys.modules[__name__], "Tier1", partial(Some, unclear=(dropped,)))
    options = ("--role", "grader", "--claims", "4")
    for first in (True, False):
        code, client = check(content, *options)
        assert code == 0 and bool(client.made) == first
        shown = capsys.readouterr().out
        assert "Answers to grade: 2 of 4\n" in shown
        assert "  Left out for every model, no answer passed the check: 1\n" in shown
        assert "  Left out for every model, Claude gave none: 1\n" in shown
        assert shown.count(" 2 of 2 (100.0%)") == 2

    file = content / "tier1" / "models-1.json"
    made = file.read_text("utf-8")

    def but(**changes: Any) -> str:
        """With a change to an answer that can be used."""
        data = json.loads(made)
        (entry, *_) = [entry for entry in data["entries"] if not entry["problem"]]
        entry.update(changes)
        return json.dumps(data)

    twice = json.loads(made)
    twice["entries"].append(twice["entries"][0])
    kinds = {entry["kind"] for entry in twice["entries"]}
    other = next(kind for kind in RIGHT_GRADE if kind not in kinds)
    for changed, problem in (
        (made.replace(OPUS, HAIKU), "another topic tree"),
        ("{", "damaged"),
        (but(answer=" "), "damaged"),
        (but(question=""), "damaged"),
        (but(problem="Claude gave none"), "damaged"),
        (but(kind=other), "contradicts itself"),
        (but(claim_id="Z-c1"), "contradicts itself"),
        (json.dumps(twice), "contradicts itself"),
    ):
        file.write_text(changed, "utf-8")
        assert check(content, *options)[0] == 1
        error = capsys.readouterr().err
        assert problem in error and "Move it away to make a new one" in error
        assert file.read_text("utf-8") == changed
    with one_at_a_time(file.with_suffix(".lock")):
        monkeypatch.setattr("interviewer.locks.LOCK_SECONDS", 0.1)
        assert check(content, *options)[0] == 1
    assert "Another run makes these answers" in capsys.readouterr().err


def test_topic_modelers_build_a_tree_each_and_keep_the_real_one(
    docs: Path,  # noqa: F811
    check: Check,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "AgentSdkClient", lambda models: Modeler())
    assert main(["topics", "build", str(docs)]) == 0
    before = {file: file.read_bytes() for file in docs.rglob("*") if file.is_file()}
    capsys.readouterr()

    code, client = check(docs, "--role", "topic_modeler", bad=(SONNET,))
    assert code == 0
    assert {file: file.read_bytes() for file in docs.rglob("*") if file.is_file()} == before
    assert client.modeler.prompts and not client.tier1.prompts
    assert "chunk_summarizer" not in {role for role, _ in client.modeler.prompts}
    shown = capsys.readouterr().out
    # Three tries for the plan, each with a lookup. Then a plan and three main topics.
    assert re.search(rf"^{SONNET} +0 of 3 \(0.0%\) +2 +6 ", shown, re.MULTILINE)
    assert "  It did not get a topic tree done.\n" in shown
    assert re.search(rf"^{OPUS} +4 of 4 \(100.0%\) +0 +8 ", shown, re.MULTILINE)
    assert f"Chosen: {OPUS}, because {SONNET} falls short" in shown

    assert check(docs, "--role", "topic_modeler", bad=(SONNET, OPUS))[0] == 0
    shown = capsys.readouterr().out
    assert shown.count("  It did not get a topic tree done.\n") == 2
    assert "Not settled" in shown and "Chosen" not in shown and "The best" not in shown


def test_other_errors_stop_the_check(
    content: Path,
    check: Check,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert check(content, "--role", "grader", "--claims", "3", fails=OPUS)[0] == 1
    shown = capsys.readouterr()
    assert "Claude is gone" in shown.err and "Chosen" not in shown.out
    lines = map(json.loads, settings.log_file.read_text("utf-8").splitlines())
    ends = [line for line in lines if line["event"] == "tier1.models.end"]
    assert [(end["model"], end["finished"]) for end in ends] == [(SONNET, True), (OPUS, False)]
    assert (ends[0]["good"], ends[0]["total"], ends[0]["calls"]) == (3, 3, 3)
    # Which comparison these numbers are from.
    about = {"workspace": content.name, "seed": 1, "claims": 3, "answers": 3, "left_out": 0}
    assert ends[0].items() >= about.items()
    assert ends[0]["questions_from"] == OPUS and ends[0]["configured"]["grader"] == SONNET
    assert len(ends[0]["tree"]) == 64


def test_no_answer_to_grade(
    content: Path, check: Check, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    every = [claim.id for _, topic in TREE.walk() for claim in topic.claims]
    monkeypatch.setattr(sys.modules[__name__], "Tier1", partial(Tier1, unclear=tuple(every)))
    assert check(content, "--role", "grader", "--claims", "1")[0] == 1
    assert "No answer passed the check, so there is nothing to grade" in capsys.readouterr().err


def test_the_choice() -> None:
    def result(good: int, finished: bool = True) -> Result:
        return Result("", good, 100, finished)

    for own, stronger, place in [
        (90, 100, 0),
        (89, 90, 1),
        (89, 89, None),
        (0, 1, None),
    ]:
        pair = [result(own), result(stronger)]
        assert choose("grader", pair) is (None if place is None else pair[place])
    assert choose("grader", [result(10)]) is None
    pair = [result(80, finished=False), result(80)]  # a tree beats none
    assert choose("topic_modeler", pair) is pair[1]
    assert choose("topic_modeler", [result(80, finished=False)]) is None
    assert Result("").enough("grader") is False


@pytest.mark.parametrize(
    ("model", "allowed", "stronger"),
    [
        (HAIKU, None, SONNET),
        (SONNET, None, OPUS),
        ("claude-sonnet-5-5", None, SONNET),
        ("claude-opus-5-5", None, OPUS),
        (OPUS, None, None),
        (SONNET, [HAIKU, SONNET], None),
        (HAIKU, [OPUS, HAIKU], OPUS),
        (HAIKU, ["claude-opus-5-10", OPUS, HAIKU], "claude-opus-5-10"),
        ("claude-sonnet-4-20250514", ["claude-sonnet-4-20250514", SONNET], SONNET),
        ("claude-other-1", ["claude-other-1", SONNET], None),
    ],
)
def test_the_next_stronger_model(
    tmp_path: Path, model: str, allowed: list[str] | None, stronger: str | None
) -> None:
    text = f"allowed_models = {json.dumps(allowed)}\n" if allowed else ""
    names = ("interviewer", "chunk_summarizer", "tier1_answerer", *CHECKED_ROLES)
    roles = "".join(f'{role} = "{model}"\n' for role in dict.fromkeys(names))
    (tmp_path / "models.toml").write_text(f"{text}[models]\n{roles}", "utf-8")
    models = load_model_config(tmp_path)
    assert models.next_stronger("grader") == stronger
    checked = with_candidates(models)
    names_added = {f"grader ({name})" for name in (model, stronger) if name}
    assert checked.model_for(f"interviewer ({models.strongest()})") == models.strongest()
    assert {role for role in checked.models if role.startswith("grader (")} == names_added
    assert all(checked.model_for(role) in checked.allowed for role in checked.models)
