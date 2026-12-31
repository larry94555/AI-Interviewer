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

from interviewer import cli
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.model import ModelError, Reply
from interviewer.model_config import HAIKU, SONNET, ModelConfig, load_model_config
from interviewer.role_check import CHECKED_ROLES, Result, choose, with_candidates
from interviewer.tier1 import RIGHT_GRADE

OPUS = "claude-opus-5-6"
USAGE = Counter(
    input_tokens=400,
    cache_creation_input_tokens=100,
    cache_read_input_tokens=1000,
    output_tokens=30,
)


class Session(FakeModelSession):
    async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        async for item in super().send(prompt):
            yield replace(item, usage=USAGE) if isinstance(item, Reply) else item


class Claude(FakeModelClient):
    """Does the work of each role; ``bad`` models do it badly in the role that is checked."""

    def __init__(self, *bad: str, models: ModelConfig, fails: str = "") -> None:
        super().__init__({})
        self.bad = bad
        self.fails = fails
        self.models = models
        self.tier1 = Tier1()
        self.modeler = Modeler()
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
        yield session

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        name, _, model = role.rstrip(")").partition(" (")
        bad = model in self.bad
        if name in ("topic_modeler", "chunk_summarizer"):
            answer = self.modeler.next_answer(name, prompt)
            if model:
                self.asked.append((role, prompt))
            return {} if bad else answer
        if not model:
            return self.tier1.next_answer(role, prompt)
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
def check(monkeypatch: pytest.MonkeyPatch) -> Check:
    def check(workspace: Path, *options: str, bad: tuple[str, ...] = (), fails: str = "") -> Any:
        made: list[Claude] = []

        def client(models: ModelConfig) -> Claude:
            made.append(Claude(*bad, models=models, fails=fails))
            return made[-1]

        monkeypatch.setattr(cli, "AgentSdkClient", client)
        return main(["harness", "models", str(workspace), *options]), made[-1]

    return check


@pytest.fixture
def content(settings: Settings, tmp_path: Path) -> Path:  # noqa: F811
    return make_workspace(settings, tmp_path, "word\n" * 600)[0]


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
    code, client = check(content, *options)
    assert code == 0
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

    # The answers are there now. A model that gives no usable answer counts as wrong.
    code, client = check(content, *options, bad=(own,))
    assert code == 0 and client.tier1.graded == (4 if role == "grader" else 0)
    shown = capsys.readouterr().out
    again = 8 if role == "grader" else 4  # 3 tries in all, or 2
    assert re.search(rf"^{own} +0 of 4 \(0.0%\) +{again} +{again + 4} ", shown, re.MULTILINE)
    assert f"Chosen: {stronger}, because {own} falls short, and this one does better\n" in shown

    assert check(content, *options, bad=(own, stronger))[0] == 0
    shown = capsys.readouterr().out
    assert f"Chosen: {own}, because it falls short, but {stronger} does no better\n" in shown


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

    for own, stronger, first in [
        (90, 100, True),  # good enough
        (89, 90, False),
        (89, 89, True),  # no better
        (89, 80, True),
    ]:
        pair = [result(own), result(stronger)]
        assert choose("grader", pair) is pair[0 if first else 1]
    alone = [result(10)]
    assert choose("grader", alone) is alone[0]
    pair = [result(80, finished=False), result(70)]  # a tree beats none
    assert choose("topic_modeler", pair) is pair[1]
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
    assert {role for role in checked.models if role.startswith("grader (")} == names_added
    assert all(checked.model_for(role) in checked.allowed for role in checked.models)
