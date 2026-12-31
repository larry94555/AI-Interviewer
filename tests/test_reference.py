"""The real grader's grade of every claim beside the right one, with a stand-in for Claude."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, ScriptedAnswer
from test_ask import make_workspace, settings  # noqa: F401
from test_tier1 import QUESTION, reads, text

from interviewer import cli, grader, tier1
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.grader import SYSTEM_PROMPT
from interviewer.locks import one_at_a_time
from interviewer.model import ModelError
from interviewer.reference import BATCH, SIDE_BY_SIDE, Entry, Reference
from interviewer.tier1 import RIGHT_GRADE, TRIES, Assignment, assign, if_nothing_skipped
from interviewer.tree import TopicTree


class Claude(FakeModelClient):
    """Answers as it is told, reads each answer right, and grades it right.

    ``wrong``: the grade it gives an answer of a kind instead. ``unclear``: the ids of the claims
    whose answers never pass the check. ``fails``: the number of the grade that raises an error.
    """

    def __init__(
        self,
        wrong: dict[str, str] | None = None,
        unclear: tuple[str, ...] = (),
        fails: int | None = None,
    ) -> None:
        super().__init__({})
        self.wrong = wrong or {}
        self.unclear = unclear
        self.fails = fails
        self.graded = 0

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        self.prompts.append((role, prompt))
        if role == "interviewer":
            return QUESTION
        if role == "tier1_answerer" and "The answer:" not in prompt:
            (kind,) = re.findall(r"^(?:How this person answers\. )(.+?):", prompt, re.MULTILINE)
            return text(f"My answer is {kind.lower()}.")
        (kind,) = re.findall(r"My answer is (.+)\.", prompt)
        if role == "tier1_answerer":
            dropped = any(f"Statement {id_}\n" in prompt for id_ in self.unclear)
            return reads("unclear", question="does not test it") if dropped else reads(kind)
        self.graded += 1
        if self.graded == self.fails:
            raise ModelError("Claude is gone")
        grade = self.wrong.get(kind, RIGHT_GRADE[kind])
        return {"quotes": [{"turn": 2, "words": f"IS {kind}"}], "grade": grade}


Make = Callable[..., int]


@pytest.fixture
def content(settings: Settings, tmp_path: Path) -> tuple[Path, TopicTree]:  # noqa: F811
    return make_workspace(settings, tmp_path, "word\n" * 600)


@pytest.fixture
def make(content: tuple[Path, TopicTree], monkeypatch: pytest.MonkeyPatch) -> Make:
    def make(client: FakeModelClient, *options: str, profile: str = "uniform_partial") -> int:
        monkeypatch.setattr(cli, "AgentSdkClient", lambda models: client)
        return main(["harness", "reference", str(content[0]), "--profile", profile, *options])

    return make


def file_of(workspace: Path, profile: str = "uniform_partial") -> Path:
    return workspace / "tier1" / f"{profile}-1.json"


def saved(workspace: Path, profile: str = "uniform_partial") -> Reference:
    return Reference.model_validate_json(file_of(workspace, profile).read_bytes())


def known(entry: Entry) -> tuple[Any, ...]:
    return entry.claim_id, entry.topic_id, entry.claim, entry.truth, entry.kind, entry.evaded


def assigned(a: Assignment) -> tuple[Any, ...]:
    return a.claim.id, a.topic_id, a.claim.text, a.truth, a.kind, a.evaded


@pytest.mark.parametrize("profile", ["uniform_partial", "evasive"])
def test_every_claim_has_its_grade_beside_the_right_one(
    content: tuple[Path, TopicTree],
    make: Make,
    capsys: pytest.CaptureFixture[str],
    profile: str,
) -> None:
    workspace, tree = content
    asked = assign(tree, profile, 1, 10_000)
    skipped = if_nothing_skipped(asked)
    assert bool(skipped) == (profile == "evasive")
    everything = asked + skipped
    client = Claude(wrong={"partly correct": "Met"})
    assert make(client, profile=profile) == 0
    reference = saved(workspace, profile)
    assert (reference.claims, reference.complete) == (len(asked), True)
    assert [known(entry) for entry in reference.entries] == [assigned(a) for a in asked]
    assert [known(entry) for entry in reference.if_answered] == [assigned(a) for a in skipped]
    for entry in reference.entries + reference.if_answered:
        assert entry.right_grade == RIGHT_GRADE[entry.kind]
        assert entry.grade == ("Met" if entry.kind == "partly correct" else entry.right_grade)
        assert entry.question == "Hello! Why is there a cache?"
        assert entry.quotes == (f"is {entry.kind}",)  # in the words of the answer
    assert len(client.prompts) == 4 * len(everything)

    shown = capsys.readouterr().out
    assert f"Claude calls that follow: {4 * len(everything)} to {10 * len(everything)}" in shown
    for part, answers in zip(
        shown.split("Skipped claims once more"), (asked, skipped), strict=False
    ):
        partly = sum(a.kind == "partly correct" for a in answers)
        right = len(answers) - partly
        row = rf"^partly correct +{partly} +0 +0 +0   Partially met$"
        assert re.search(row, part, re.MULTILINE)
        share = f"({100 * right / len(answers):.1f}%)"
        assert f"Graded right: {right} of {len(answers)} {share}\n" in part
    assert ("Skipped claims once more" in shown) == bool(skipped)
    assert "The reference is complete.\n" in shown


def test_a_skipped_claim_is_also_graded_by_how_it_would_be_answered(
    content: tuple[Path, TopicTree], make: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace, tree = content
    evaded = {a.claim.id: a for a in assign(tree, "evasive", 1, 10_000) if a.evaded}
    # The grader takes misconceptions for more than they are, but not "I don't know".
    assert make(Claude(wrong={"misconception": "Met"}), profile="evasive") == 0
    reference = saved(workspace, "evasive")
    assert {e.grade for e in reference.entries if e.evaded} == {"Not met"}
    again = {entry.claim_id: entry for entry in reference.if_answered}
    for id_, a in evaded.items():
        if a.if_answered == "does not know":  # the answer is the same, and so is its grade
            assert id_ not in again
        else:
            assert again[id_].kind == a.if_answered
            wrong = a.if_answered == "misconception"
            assert again[id_].grade == ("Met" if wrong else "Partially met")
    assert {e.kind for e in again.values()} == {"partly correct", "misconception"}

    # The wrong grades of the answers that this candidate never gave are counted apart.
    own, _, other = capsys.readouterr().out.partition("Skipped claims once more")
    wrong_own = sum(entry.kind == "misconception" for entry in reference.entries)
    wrong_other = sum(entry.kind == "misconception" for entry in again.values())
    size = len(reference.entries)
    assert f"Graded right: {size - wrong_own} of {size} " in own
    assert f"Graded right: {len(again) - wrong_other} of {len(again)} " in other

    client = Claude()
    assert make(client, profile="evasive") == 0
    assert client.prompts == []


def test_the_real_grader_gets_only_what_was_said(
    content: tuple[Path, TopicTree],
    make: Make,
    settings: Settings,  # noqa: F811
) -> None:
    client = Claude()
    assert make(client, "--claims", "1") == 0
    (entry,) = saved(content[0]).entries
    assert client.system_prompts.count(SYSTEM_PROMPT) == 1
    (prompt,) = [prompt for role, prompt in client.prompts if role == "grader"]
    for part in (entry.claim, "From synthetic.md:", entry.question, entry.answer):
        assert part in prompt
    assert "Quotes can only be from turn 2." in prompt
    assert "How this person answers" not in prompt and entry.right_grade not in prompt

    lines = map(json.loads, settings.log_file.read_text("utf-8").splitlines())
    logged = {line["event"]: line for line in lines if line["event"].startswith("tier1.")}
    assert logged["tier1.grade"]["grade"] == entry.grade
    assert logged["tier1.reference.end"]["finished"] is True
    assert "My answer" not in settings.log_file.read_text("utf-8")


def test_long_references_use_new_sessions_so_that_none_gets_long(make: Make) -> None:
    client = Claude()
    assert make(client, "--claims", str(2 * BATCH + 1)) == 0
    assert client.system_prompts.count(SYSTEM_PROMPT) == 3


def test_a_later_run_does_only_what_has_no_grade(
    content: tuple[Path, TopicTree], make: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace, tree = content
    picked = assign(tree, "uniform_partial", 1, 3)
    lost = picked[1].claim.id
    client = Claude(unclear=(lost,))
    assert make(client, "--claims", "3") == 0
    first = saved(workspace)
    assert [entry.grade is None for entry in first.entries] == [False, True, False]
    assert not first.complete
    assert first.entries[1].refused == ("the question does not test it",) * TRIES
    assert client.graded == 2
    shown = capsys.readouterr().out
    assert f"Claim {lost}: right is" in shown and "dropped, no answer passed the check" in shown
    assert "Dropped, without a grade: 1\n" in shown
    assert f"Claims of the tree with a grade: 2 of {first.claims}\nNot complete:" in shown

    client = Claude()
    assert make(client) == 0
    second = saved(workspace)
    assert client.graded == second.claims - 2
    assert {first.entries[0], first.entries[2]} < set(second.entries)
    assert all(entry.grade for entry in second.entries)

    capsys.readouterr()
    client = Claude()
    assert make(client) == 0
    assert client.prompts == []
    shown = capsys.readouterr().out
    assert "answers to do: 0\n" in shown and "Claude calls" not in shown


def test_what_is_done_is_kept_when_claude_fails(
    content: tuple[Path, TopicTree],
    make: Make,
    capsys: pytest.CaptureFixture[str],
    settings: Settings,  # noqa: F811
) -> None:
    assert make(Claude(fails=5), "--claims", str(BATCH)) == 1
    shown = capsys.readouterr()
    assert "Not finished. What is done is saved" in shown.out
    assert "Claude is gone" in shown.err
    assert len(saved(content[0]).entries) == 4
    lines = map(json.loads, settings.log_file.read_text("utf-8").splitlines())
    failed = [line["event"] for line in lines if line["level"] == "ERROR"]
    assert failed == ["tier1.grade", "tier1.reference.end"]

    client = Claude()
    assert make(client, "--claims", str(BATCH)) == 0
    assert client.graded == BATCH - 4


def test_no_new_sessions_start_after_an_error(make: Make) -> None:
    client = Claude(fails=1)
    assert make(client) == 1
    assert client.system_prompts.count(SYSTEM_PROMPT) == SIDE_BY_SIDE


@pytest.mark.parametrize("changed", ["prompts", "tree", "assignment"])
def test_grades_made_with_something_else_are_not_mixed_or_lost(
    content: tuple[Path, TopicTree],
    make: Make,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    changed: str,
) -> None:
    workspace, _ = content
    assert make(Claude(), "--claims", "2") == 0
    file = file_of(workspace)
    if changed == "prompts":
        monkeypatch.setattr(grader, "PROMPTS_VERSION", "grader-next")
    elif changed == "tree":
        topics = workspace / "topics.json"
        text = topics.read_text("utf-8")
        topics.write_text(text.replace('"easy"', '"hard"', 1), "utf-8")
    else:  # such as after a change of the simulator
        first = saved(workspace).entries[0]
        other = first.model_copy(update={"evaded": not first.evaded})
        reference = saved(workspace).model_copy(update={"entries": (other,)})
        file.write_text(reference.model_dump_json(), "utf-8")
    before = file.read_bytes()
    client = Claude()
    assert make(client) == 1
    assert "was made with another topic tree, model or version" in capsys.readouterr().err
    assert client.prompts == [] and file.read_bytes() == before


def test_looking_the_tree_over_does_not_make_the_grades_useless(
    content: tuple[Path, TopicTree], make: Make
) -> None:
    workspace, _ = content
    assert make(Claude(), "--claims", "2") == 0
    topics = workspace / "topics.json"
    tree = json.loads(topics.read_text("utf-8"))
    topics.write_text(json.dumps(tree | {"needs_review": not tree["needs_review"]}), "utf-8")
    assert make(Claude(), "--claims", "2") == 0


def test_a_damaged_reference_is_not_replaced(
    content: tuple[Path, TopicTree], make: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    file = file_of(content[0])
    file.parent.mkdir()
    file.write_text("{}", "utf-8")
    assert make(Claude()) == 1
    assert "is damaged:" in capsys.readouterr().err
    assert file.read_text("utf-8") == "{}"


def twice(reference: dict[str, Any]) -> None:
    reference["entries"].append(reference["entries"][0])


def in_the_wrong_list(reference: dict[str, Any]) -> None:
    reference["if_answered"].append(reference["entries"].pop())


def change(**values: Any) -> Callable[[dict[str, Any]], None]:
    return lambda reference: reference["entries"][0].update(values)


@pytest.mark.parametrize(
    ("damage", "problem"),
    [
        (change(right_grade="Not answered"), "right_grade does not follow from kind"),
        (change(refused=["the answer reads as unclear"] * TRIES), "unless every try was refused"),
        (change(grade=None), "unless every try was refused"),
        (change(quotes=[]), "unless every try was refused"),
        (change(quotes=["never said"]), "a quote is not in the answer"),
        (twice, "do not fit together"),
        (in_the_wrong_list, "do not fit together"),
        (lambda reference: reference.update(complete=True), "do not fit together"),
        (lambda reference: reference.update(claims=2), "do not fit together"),
    ],
)
def test_a_reference_that_contradicts_itself_is_refused(
    content: tuple[Path, TopicTree],
    make: Make,
    capsys: pytest.CaptureFixture[str],
    damage: Callable[[dict[str, Any]], None],
    problem: str,
) -> None:
    file = file_of(content[0])
    assert make(Claude(), "--claims", "2") == 0
    reference = json.loads(file.read_text("utf-8"))
    damage(reference)
    file.write_text(json.dumps(reference), "utf-8")
    before = file.read_bytes()
    client = Claude()
    assert make(client, "--claims", "2") == 1
    error = capsys.readouterr().err
    assert "is damaged:" in error and problem in error and "Move it away" in error
    assert client.prompts == [] and file.read_bytes() == before


def test_two_runs_cannot_make_the_same_reference(
    content: tuple[Path, TopicTree],
    make: Make,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("interviewer.locks.LOCK_SECONDS", 0.05)
    lock = file_of(content[0]).with_suffix(".lock")
    lock.parent.mkdir()
    with one_at_a_time(lock):
        assert make(Claude()) == 1
    assert "Another run makes this reference" in capsys.readouterr().err


def test_a_folder_that_cannot_be_used_is_an_error_without_calls(
    content: tuple[Path, TopicTree], make: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    (content[0] / "tier1").write_text("a file", "utf-8")
    client = Claude()
    assert make(client) == 1
    assert "cannot use" in capsys.readouterr().err
    assert client.prompts == []


def test_each_kind_of_answer_has_a_right_grade() -> None:
    assert RIGHT_GRADE.keys() == tier1._HOW.keys()
