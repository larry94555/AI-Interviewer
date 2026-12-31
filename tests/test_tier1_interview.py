"""Whole interviews with a made up candidate, with a stand-in for Claude."""

import asyncio
import re
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from datetime import datetime, timedelta, tzinfo
from itertools import count
from pathlib import Path
from typing import Any, Self

import pytest
from fake_model import FakeModelClient, ScriptedAnswer
from test_ask import make_workspace, settings  # noqa: F401
from test_grader import SCORES
from test_interview_store import events
from test_tier1 import reads, text

from interviewer import cli, grader, tier1_interview
from interviewer.accuracy import ScoringSnapshot
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.harness import PUBLISHING_LOCK, changing_report
from interviewer.harness_report import tier1_part, write_report
from interviewer.interview_store import load_interview
from interviewer.locks import one_at_a_time
from interviewer.metrics import MAX_BIAS
from interviewer.model import ModelError
from interviewer.reference import Reference
from interviewer.score import mastery_score, topic_scores
from interviewer.scoring_inputs import Evidence
from interviewer.tier1 import RIGHT_GRADE, Assignment, Kind, assign
from interviewer.tier1_interview import SavedInterview
from interviewer.tree import TopicTree

LIVE = "What about this?"  # a question of the interview; those of the reference are others


class Claude(FakeModelClient):
    """Interviews, answers as it is told, and reads and grades each answer right.

    ``follow_up``: the interviewer asks once more about each claim. ``unclear``: the ids of the
    claims whose answers never pass the check. ``unfair``: those whose question gives it away.
    ``interview``, ``reference``: the grade it gives an
    answer of a kind there instead. ``fails``: raises an error at the first prompt with this text.
    ``resumed``: the interview is over already.
    """

    def __init__(
        self,
        *,
        follow_up: bool = False,
        unclear: tuple[str, ...] = (),
        unfair: tuple[str, ...] = (),
        interview: Mapping[Kind, str] | None = None,
        reference: Mapping[Kind, str] | None = None,
        fails: str = "",
        resumed: bool = False,
    ) -> None:
        super().__init__({})
        self.follow_up = follow_up
        self.unclear = unclear
        self.unfair = unfair
        self.wrong = {True: interview or {}, False: reference or {}}
        self.fails = fails
        self.resumed = resumed

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        self.prompts.append((role, prompt))
        if self.fails and self.fails in prompt:
            raise ModelError("Claude is gone")
        kinds = re.findall(r"My answer is (.+)\.", prompt)
        if role == "interviewer":
            return self._ask(prompt, kinds)
        if role == "tier1_answerer" and "The answer:" not in prompt:
            (kind,) = re.findall(r"(?:person answers|same question)\. (.+?):", prompt, re.MULTILINE)
            return text(f"My answer is {kind.lower()}.")
        if role == "tier1_answerer":
            dropped = any(f"Statement {id_}\n" in prompt for id_ in self.unclear)
            told = any(f"Statement {id_}\n" in prompt for id_ in self.unfair)
            question = "gives it away" if told else "fair"
            return reads("unclear" if dropped else kinds[-1], question=question)
        if prompt.startswith("The margin is"):
            return SCORES
        if prompt.startswith("The statements:"):
            return {"leaks": []}
        turn = int(prompt.rstrip(".").split(" ")[-1])  # the last one that it may quote
        grade = self.wrong[LIVE in prompt].get(kinds[-1], RIGHT_GRADE[kinds[-1]])
        return {"quotes": [{"turn": turn, "words": f"is {kinds[-1]}"}], "grade": grade}

    def _ask(self, prompt: str, kinds: list[str]) -> ScriptedAnswer:
        if not kinds:
            live = len(self.of("interviewer")) == 1 and not self.resumed
            return ["Hello! ", LIVE if live else "Why is there a cache?"]
        if self.follow_up and "Follow up" in prompt.rpartition("The first line can only be")[2]:
            return ["Follow up\n", "Can you say more?"]
        grade = RIGHT_GRADE[kinds[-1]]  # type: ignore[index]
        (after,) = re.findall(
            rf"If your grade is (?:[^,]* or )?{grade}(?: or [^,]*)?, (.+)", prompt
        )
        return [f"{grade}\n", "Goodbye." if "is over" in after else f"Thanks. {LIVE}"]

    def of(self, role: str) -> list[str]:
        return [prompt for r, prompt in self.prompts if r == role]


Run = Callable[..., int]


@pytest.fixture
def content(settings: Settings, tmp_path: Path) -> tuple[Path, TopicTree]:  # noqa: F811
    return make_workspace(settings, tmp_path, "word\n" * 600)


@pytest.fixture
def run(content: tuple[Path, TopicTree], monkeypatch: pytest.MonkeyPatch) -> Run:
    runs = count()

    def run(
        client: FakeModelClient, profile: str = "uniform_partial", questions: int = 4, seed: int = 1
    ) -> int:
        later = timedelta(seconds=next(runs))

        class Clock(datetime):  # each second has one interview, whose folder is named after it
            @classmethod
            def now(cls, tz: tzinfo | None = None) -> Self:
                return super().now(tz) + later

        monkeypatch.setattr("interviewer.interview_store.datetime", Clock)
        monkeypatch.setattr(cli, "AgentSdkClient", lambda models: client)
        what = ["harness", "interview", str(content[0]), "--profile", profile]
        return main([*what, "--questions", str(questions), "--seed", str(seed)])

    return run


def file_of(workspace: Path, profile: str = "uniform_partial", questions: int = 4) -> Path:
    return workspace / "tier1" / "interviews" / f"{profile}-1-{questions}.json"


def saved(workspace: Path, profile: str = "uniform_partial", questions: int = 4) -> SavedInterview:
    return SavedInterview.model_validate_json(file_of(workspace, profile, questions).read_bytes())


def asked_in(workspace: Path, interview: SavedInterview) -> list[str]:
    """The claims with an answer, in the order asked."""
    done = load_interview(workspace / "tier1" / "interviews" / interview.folder)
    assert done.end and done.end.reason == "user"
    return [move.claim_id for move in done.moves if move.claim_id != done.end.left_open]


def everything(tree: TopicTree, profile: str) -> dict[str, Assignment]:
    return {a.claim.id: a for a in assign(tree, profile, 1, 10_000)}


def pool(tree: TopicTree, asked: list[str]) -> list[str]:
    """Every claim of the topics that were reached."""
    pools = [[claim.id for claim in topic.claims] for _, topic in tree.walk()]
    return [id_ for ids in pools if set(ids) & set(asked) for id_ in ids]


@pytest.mark.parametrize("profile", ["uniform_partial", "evasive"])
def test_the_score_is_compared_with_every_claim_of_the_topics_reached(
    content: tuple[Path, TopicTree],
    run: Run,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    profile: str,
) -> None:
    workspace, tree = content
    assert tree.needs_review  # it does not matter here
    client = Claude()
    assert run(client, profile, 6) == 0
    interview = saved(workspace, profile, 6)
    result = interview.result
    assert result
    who = everything(tree, profile)
    asked = asked_in(workspace, interview)
    reached = pool(tree, asked)
    assert len(asked) == result.asked == 6 and len(reached) > 6

    def score(grades: dict[str, Any]) -> float:
        return mastery_score(topic_scores(tree, grades))

    assert result.mastery == score({id_: RIGHT_GRADE[who[id_].kind] for id_ in asked})
    assert result.sampling_reference == score({i: RIGHT_GRADE[who[i].kind] for i in reached})
    answered = {i: RIGHT_GRADE[who[i].if_answered] for i in reached}
    assert result.answered_reference == score(answered)
    assert (result.answered_reference > result.sampling_reference) == (profile == "evasive")
    assert result.true_mastery == score({id_: a.truth for id_, a in who.items()})
    assert (result.split, result.policy, interview.misread, interview.assumed) == (
        "held_out",
        "adaptive",
        (),
        (),
    )

    # Only what the comparison needs was answered once more.
    file = workspace / "tier1" / f"{profile}-1.json"
    reference = Reference.model_validate_json(file.read_bytes())
    assert {entry.claim_id for entry in reference.entries} == set(reached) - set(asked)
    skipped = {i for i in reached if who[i].evaded and who[i].if_answered != who[i].kind}
    assert {entry.claim_id for entry in reference.if_answered} == skipped

    shown = capsys.readouterr().out
    assert f"Mastery Score: {result.mastery:.2f}\n" in shown
    assert f"had been asked: {result.sampling_reference:.2f}\n" in shown
    assert "Not judged: it is for 25 to 40 questions" in shown
    topics = sum(1 for _ in tree.walk())
    covered = f"Covered: 1 of 7 profiles, 1 interviews, a tree of {topics} topics (T-2 is for at"
    assert f"{covered} most 60)\n" in shown
    assert "\nT-3: open, as only 1 of 7 profiles are covered\n" in shown
    page = settings.harness_report_file.read_text("utf-8")
    assert f"<td>{profile}</td><td>1</td>" in tier1_part(settings.harness_report_file)
    assert "No simulated interviews yet" in page
    assert not settings.interviews_dir.exists()  # that is for the interviews of the user
    (measured,) = events(settings, "tier1.interview.measured")
    assert measured["mastery"] == result.mastery
    log = settings.log_file.read_text("utf-8")
    assert "My answer" not in log

    client = Claude()
    assert run(client, profile, 6) == 0
    assert client.prompts == [] and saved(workspace, profile, 6) == interview


def test_a_claim_asked_keeps_the_grade_it_got(content: tuple[Path, TopicTree], run: Run) -> None:
    workspace, tree = content
    # The same kinds of answer get another grade in the interview than in the reference.
    kinds = dict.fromkeys(RIGHT_GRADE, "Met"), dict.fromkeys(RIGHT_GRADE, "Not met")
    assert run(Claude(interview=kinds[0], reference=kinds[1])) == 0
    interview = saved(workspace)
    assert interview.result
    asked = asked_in(workspace, interview)
    grades: dict[str, Any] = {id_: "Met" for id_ in asked}
    assert interview.result.mastery == mastery_score(topic_scores(tree, grades))
    for id_ in pool(tree, asked):
        grades.setdefault(id_, "Not met")
    assert interview.result.sampling_reference == mastery_score(topic_scores(tree, grades))


def test_after_a_follow_up_all_answers_about_the_claim_are_read_together(
    content: tuple[Path, TopicTree], run: Run
) -> None:
    client = Claude(follow_up=True)
    assert run(client, questions=2) == 0
    interview = saved(content[0], questions=2)
    done = load_interview(content[0] / "tier1" / "interviews" / interview.folder)
    kinds = [turn.kind for turn in done.turns]
    assert kinds == [None, None, "Follow up", None, None, None, "Follow up", None, None]
    first, check, second, check_both = client.of("tier1_answerer")[:4]
    assert "This was said about it before" not in first
    answer = done.turns[1].text
    assert f"Interviewer: Hello! {LIVE}\n\nPerson: {answer}\n" in second
    assert "The question:" in second and "Can you say more?" in second
    assert check.count(answer) == 1 and check_both.count(answer) == 2
    assert LIVE in check_both and "Can you say more?" in check_both
    # The other claim starts anew.
    assert "This was said about it before" not in client.of("tier1_answerer")[4]


def test_answers_that_never_pass_the_check_are_named(
    content: tuple[Path, TopicTree],
    run: Run,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace, tree = content
    assert run(Claude()) == 0
    asked = asked_in(workspace, saved(workspace))
    file_of(workspace).unlink()
    (workspace / "tier1" / "uniform_partial-1.json").unlink()
    other = next(id_ for id_ in pool(tree, asked) if id_ not in asked)
    capsys.readouterr()
    assert run(Claude(unclear=(asked[0], other))) == 0  # the same questions again
    interview = saved(workspace)
    assert asked_in(workspace, interview) == asked
    assert (interview.misread, interview.assumed) == ((asked[0],), (other,))
    assert interview.result
    who = everything(tree, "uniform_partial")
    right = {id_: RIGHT_GRADE[who[id_].kind] for id_ in pool(tree, asked)}
    assert interview.result.sampling_reference == mastery_score(topic_scores(tree, right))
    shown = capsys.readouterr().out
    assert f"were given: {asked[0]}\n" in shown
    assert f"no answer passed the check: {other}\n" in shown
    assert_not_judged(shown, settings)


def assert_not_judged(shown: str, settings: Settings) -> None:  # noqa: F811
    """The one interview there is counts for no target, in the console or in the report."""
    assert "Fully checked: none yet\n" in shown
    assert "Not fully checked, so no evidence for the target:\n" in shown
    part = tier1_part(settings.harness_report_file)
    judged, _, others = part.partition("Not fully checked, so not judged")
    assert "None yet." in judged and "uniform_partial" not in judged
    assert "<td>uniform_partial</td><td>1</td>" in others
    assert not any(mark in part for mark in ("✓", "✗", "open"))


@pytest.mark.parametrize("problem", ["misread", "assumed", "unfair"])
def test_one_thing_that_was_not_checked_keeps_an_interview_from_being_judged(
    content: tuple[Path, TopicTree],
    run: Run,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    problem: str,
) -> None:
    workspace, tree = content
    assert run(Claude(), questions=25) == 0
    asked = asked_in(workspace, saved(workspace, questions=25))
    other = next(id_ for id_ in pool(tree, asked) if id_ not in asked)
    assert "✓" in tier1_part(settings.harness_report_file)
    file_of(workspace, questions=25).unlink()
    (workspace / "tier1" / "uniform_partial-1.json").unlink()
    capsys.readouterr()
    clients = {
        "misread": Claude(unclear=(asked[3],)),
        "assumed": Claude(unclear=(other,)),
        "unfair": Claude(unfair=(asked[3],)),
    }
    assert run(clients[problem], questions=25) == 0
    interview = saved(workspace, questions=25)
    named = {name: getattr(interview, name) for name in clients}
    claim = other if problem == "assumed" else asked[3]
    assert named == {name: (claim,) if name == problem else () for name in clients}
    shown = capsys.readouterr().out
    assert_not_judged(shown, settings)
    if problem == "unfair":
        assert "checked; the question gives it away\n" in shown


@pytest.mark.parametrize("role", ["the interviewer", "the candidate"])
def test_an_interview_that_fails_is_not_used(
    content: tuple[Path, TopicTree],
    run: Run,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    role: str,
) -> None:
    fails = "The first line can only be" if role == "the interviewer" else "How this person"
    assert run(Claude(fails=fails)) == 1
    shown = capsys.readouterr()
    assert "Claude is gone" in shown.err
    assert "did not reach its end. The next run begins a new one." in shown.out
    assert not file_of(content[0]).exists()
    (end,) = events(settings, "tier1.interview.end")
    assert end["finished"] is False
    (over,) = events(settings, "interview.end")
    assert over["reason"] == "closed"


@pytest.mark.parametrize("step", ["grading", "reference"])
def test_after_the_interview_a_run_goes_on_where_it_stopped(
    content: tuple[Path, TopicTree], run: Run, step: str
) -> None:
    workspace, _ = content
    fails = "The margin is" if step == "grading" else "Why is there a cache?"
    assert run(Claude(fails=fails)) == 1
    before = saved(workspace)
    assert before.result is None
    client = Claude(resumed=True)
    assert run(client) == 0
    assert saved(workspace).folder == before.folder
    assert not any(LIVE in prompt for prompt in client.of("tier1_answerer"))
    if step == "reference":
        assert not any(LIVE in prompt for prompt in client.of("grader"))


def test_scores_that_stay_provisional_are_not_measured(
    content: tuple[Path, TopicTree],
    run: Run,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad = Evidence(turn=2, start=0, end=2, quote="no")
    monkeypatch.setattr(grader, "find_quotes", lambda *_: (bad,))
    for _ in range(2):  # they are made again once only
        assert run(Claude()) == 1
        error = capsys.readouterr().err
        assert "has no final scores, so it cannot be measured:" in error and "move the" in error
    assert saved(content[0]).result is None


def test_interviews_that_cannot_be_compared_are_left_out(
    content: tuple[Path, TopicTree],
    run: Run,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = content
    assert run(Claude()) == 0
    assert run(Claude(), questions=2) == 0  # another length
    assert run(Claude(), "core_only") == 0
    capsys.readouterr()
    assert run(Claude(), seed=2) == 0
    shown = capsys.readouterr().out
    assert re.search(r"^uniform_partial +2 ", shown, re.MULTILINE)
    assert re.search(r"^all profiles +3 ", shown, re.MULTILINE)
    assert "Left out" not in shown

    file_of(workspace, "random").write_text("{}", "utf-8")  # damaged
    monkeypatch.setattr(grader, "PROMPTS_VERSION", "grader-next")
    client = Claude()
    assert run(client) == 1  # made with something else, and not replaced
    assert "Move it away to make a new one" in capsys.readouterr().err
    assert client.prompts == []
    assert run(Claude(), "evasive") == 0
    shown = capsys.readouterr().out
    assert "Left out, as not finished or made with something else: 4\n" in shown
    part = tier1_part(settings.harness_report_file)
    assert "<td>evasive</td><td>1</td>" in part and "uniform_partial" not in part


def test_interviews_with_other_settings_of_the_scores_are_not_compared(
    content: tuple[Path, TopicTree],
    run: Run,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert run(Claude()) == 0
    before = file_of(content[0]).read_bytes()
    # As after an update of the app with other priors.
    for module in ("tier1_interview", "interview_store"):
        monkeypatch.setattr(
            f"interviewer.{module}.snapshot_with", lambda _: ScoringSnapshot(priors="uniform")
        )
    client = Claude()
    assert run(client) == 1  # not shown as if it were of the new ones
    assert "question policy or settings of the scores" in capsys.readouterr().err
    assert client.prompts == [] and file_of(content[0]).read_bytes() == before
    assert run(Claude(), seed=2) == 0
    shown = capsys.readouterr().out
    assert re.search(r"^uniform_partial +1 ", shown, re.MULTILINE)
    assert "made with something else: 1\n" in shown
    assert "policy adaptive, priors uniform, calibration none" in tier1_part(
        settings.harness_report_file
    )


def test_a_length_that_the_target_is_about_is_judged(
    run: Run,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(Claude(), questions=25) == 0
    assert f"a bias within {MAX_BIAS}, an error of at most 8\n" in capsys.readouterr().out
    assert re.search(r"[+-]\d+\.\d\d ✓", tier1_part(settings.harness_report_file))


def test_a_harness_run_keeps_the_interviews_in_the_report(
    run: Run,
    settings: Settings,  # noqa: F811
) -> None:
    assert run(Claude()) == 0
    report = settings.harness_report_file
    part = tier1_part(report)
    simulated = ["harness", "run", "--policy", "adaptive", "--profile", "core_only"]
    assert main([*simulated, "--runs", "8", "--questions", "3"]) == 0
    page = report.read_text("utf-8")
    assert tier1_part(report) == part and "Policy: adaptive" in page
    assert "No simulated interviews yet" not in page

    assert run(Claude()) == 0  # the other way round, and its part is there once
    assert report.read_text("utf-8") == page


def test_an_interview_that_ends_during_a_harness_run_stays_in_the_report(
    run: Run,
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert run(Claude()) == 0
    real = write_report

    def meanwhile(*args: Any) -> None:
        real(*args)
        assert run(Claude(), seed=2) == 0

    monkeypatch.setattr(cli, "write_report", meanwhile)
    simulated = ["harness", "run", "--policy", "adaptive", "--profile", "core_only"]
    assert main([*simulated, "--runs", "8", "--questions", "3"]) == 0
    assert "<td>uniform_partial</td><td>2</td>" in tier1_part(settings.harness_report_file)
    assert "Policy: adaptive" in settings.harness_report_file.read_text("utf-8")


def test_of_two_interviews_that_end_together_both_are_in_the_report(
    run: Run,
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = changing_report

    def after_another(report_file: Path) -> AbstractContextManager[None]:
        monkeypatch.setattr(cli, "changing_report", real)
        assert run(Claude(), seed=2) == 0
        return real(report_file)

    monkeypatch.setattr(cli, "changing_report", after_another)
    assert run(Claude()) == 0
    assert "<td>uniform_partial</td><td>2</td>" in tier1_part(settings.harness_report_file)


def test_a_report_that_cannot_be_changed_loses_no_interview(
    content: tuple[Path, TopicTree],
    run: Run,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = settings.harness_report_file
    report.mkdir(parents=True)
    assert run(Claude()) == 1
    assert "cannot change" in capsys.readouterr().err
    report.rmdir()
    monkeypatch.setattr("interviewer.locks.LOCK_SECONDS", 0.05)
    with one_at_a_time(report.parent / PUBLISHING_LOCK):
        assert run(Claude()) == 1
    assert "cannot lock" in capsys.readouterr().err
    client = Claude()
    assert run(client) == 0
    assert client.prompts == [] and tier1_part(report)


def test_a_slow_answer_is_no_silence(
    content: tuple[Path, TopicTree], run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("interviewer.controller.SILENCE_SECONDS", 0.2)
    monkeypatch.setattr(tier1_interview, "SILENCE_SECONDS", 0.2)
    real = tier1_interview._Person.answer

    async def slow(self: tier1_interview._Person, claim_id: str, question: str) -> str:
        await asyncio.sleep(0.6)
        return await real(self, claim_id, question)

    monkeypatch.setattr(tier1_interview._Person, "answer", slow)
    assert run(Claude(), questions=1) == 0
    done = load_interview(
        content[0] / "tier1" / "interviews" / saved(content[0], questions=1).folder
    )
    assert "Silence prompt" not in [turn.kind for turn in done.turns]


def test_what_cannot_be_used_is_an_error_without_calls(
    content: tuple[Path, TopicTree],
    run: Run,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = content
    client = Claude()
    file = file_of(workspace)
    file.parent.mkdir(parents=True)
    file.write_text("{}", "utf-8")
    assert run(client) == 1
    assert "is damaged:" in capsys.readouterr().err
    assert file.read_text("utf-8") == "{}"

    monkeypatch.setattr("interviewer.locks.LOCK_SECONDS", 0.05)
    with one_at_a_time(file.with_suffix(".lock")):
        assert run(client) == 1
    assert "Another run does this interview" in capsys.readouterr().err

    elsewhere = str(tmp_path / "docs")
    assert main(["harness", "interview", elsewhere, "--profile", "random"]) == 1
    assert "is not a workspace in" in capsys.readouterr().err

    file.unlink()
    for path in (file.with_suffix(".lock"), file.parent):
        path.unlink() if path.is_file() else path.rmdir()
    file.parent.write_text("a file", "utf-8")
    assert run(client) == 1
    assert "cannot use" in capsys.readouterr().err
    assert client.prompts == []
