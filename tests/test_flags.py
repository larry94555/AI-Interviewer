"""What makes an interview less reliable is flagged: leaks (GRADE-6) and evasion (GRADE-8)."""

import json
from pathlib import Path
from typing import Any

import pytest
from test_final_scores import combined, scores_of
from test_grader import Grade as RunGrader
from test_grader import Grader, ask, grade, graded, say, silence  # noqa: F401
from test_interview_store import (  # noqa: F401
    events,
    interview,
    models,
    settings,
    workspace,
)
from test_regrade import Run, bad_quote, change, run  # noqa: F401

from interviewer.cli import main
from interviewer.config import Settings
from interviewer.final_scores import Evasion, FinalScores, LeakFlag, final_scores
from interviewer.gate import SCORES_FILE
from interviewer.interview_store import Interview
from interviewer.model import ModelError
from interviewer.policy import Move
from interviewer.score import Grade
from interviewer.scoring_inputs import GRADING_FILE, Leak, load_grading
from interviewer.usage import CapReached, CountsBusy


def leaks(*found: tuple[str, int, str]) -> dict[str, Any]:
    return {
        "leaks": [{"claim": claim, "turn": turn, "words": words} for claim, turn, words in found]
    }


class LeakFinder(Grader):
    """Grades like ``Grader``, and gives these answers about leaks, one after the other."""

    def __init__(self, *answers: dict[str, Any] | Exception) -> None:
        super().__init__()
        self.answers = iter(answers)
        self.about_leaks: list[str] = []

    def next_answer(self, role: str, prompt: str) -> Any:
        if prompt.startswith(("The statements:", "That answer cannot be used:")):
            self.about_leaks.append(prompt)
            answer = next(self.answers)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return super().next_answer(role, prompt)


@pytest.fixture
def leaking(interview: Interview) -> Interview:  # noqa: F811
    """Turn 1 asks about A-c1 and gives it away, and turn 3 gives A-c3 away, which is asked in 5."""
    interview.add_move(Move("A", "A-c1", "test"))
    say(interview, "interviewer", "Since it caches it in memory, why is it fast?")
    say(interview, "user", "Because it caches it.")
    interview.add_move(Move("B", "B-c2", "test"))
    say(interview, "interviewer", "Right. And it is emptied every night. What about B?")
    say(interview, "user", "It caches it too.")
    ask(interview, "A-c3", "It caches it.", "At night it caches it.")
    say(interview, "interviewer", "Yes, it is emptied every night. Bye!")
    interview.finish("user")
    return interview


def saved_scores(folder: Path) -> FinalScores:
    return FinalScores.model_validate_json((folder / SCORES_FILE).read_bytes())


def test_a_question_that_gives_the_claim_away_is_flagged(
    leaking: Interview,
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = LeakFinder(
        leaks(
            ("A-c3", 3, "Emptied  every night"),
            ("A-c1", 1, "it caches it in memory"),
        )
    )
    assert grade(client) == 0
    grading = load_grading(leaking.folder)
    assert grading and grading.leaks == (
        Leak(claim_id="A-c3", turn=3, quote="emptied every night"),
        Leak(claim_id="A-c1", turn=1, quote="it caches it in memory"),
    )
    assert main(["gate", str(leaking.folder)]) == 0
    scores = saved_scores(leaking.folder)
    assert scores.leaks == (LeakFlag(claim_id="A-c1", turn=1), LeakFlag(claim_id="A-c3", turn=3))
    # It is no problem of the grades, and changes no score.
    assert not scores.provisional
    without = final_scores(leaking, scores.claims, grading.ended, grading.stated, leaks=())
    assert without == scores.model_copy(update={"leaks": ()})
    output = capsys.readouterr().out
    assert "Given away: claim A-c1, by the interviewer in turn 1\n" in output
    assert "Not checked" not in output

    (found,) = events(settings, "grade.leaks")
    assert (found["claims"], found["leaks"]) == (3, 2)
    (flagged,) = events(settings, "gate.leaks")
    assert flagged["claims"] == ["A-c1", "A-c3"]
    assert "every night" not in settings.log_file.read_text("utf-8")


def test_claude_gets_each_statement_and_all_that_was_said_until_the_last_claim_was_over(
    leaking: Interview,
    grade: RunGrader,  # noqa: F811
) -> None:
    client = LeakFinder(leaks())
    assert grade(client) == 0
    (prompt,) = client.about_leaks
    assert "\nA-c1 (over at turn 2): Statement A-c1\n" in prompt
    assert "\nA-c3 (over at turn 8): Statement A-c3\n" in prompt
    assert "The interviewer, turn 3:\n<content-" in prompt
    assert "The person, turn 8:\n<content-" in prompt and "turn 9" not in prompt


@pytest.mark.parametrize(
    ("bad", "problem"),
    [
        (("B-c1", 1, "it caches it"), "leak 1: there is no statement B-c1"),
        (("A-c1", 2, "it caches it"), "leak 1: turn 2 is not one of the interviewer's"),
        (("A-c1", 99, "it caches it"), "leak 1: turn 99 is not one of the interviewer's"),
        (("A-c1", 1, "it stores it"), "leak 1: its words are not in turn 1 like that"),
        (("A-c1", 1, " "), "leak 1: its words are not in turn 1 like that"),
        (("A-c1", 3, "emptied every night"), "leak 1: turn 3 is after all that the person said"),
    ],
)
def test_a_leak_that_is_not_there_is_asked_for_again(
    leaking: Interview,
    grade: RunGrader,  # noqa: F811
    bad: tuple[str, int, str],
    problem: str,
) -> None:
    client = LeakFinder(leaks(bad), leaks())
    assert grade(client) == 0
    assert problem in client.about_leaks[1]
    grading = load_grading(leaking.folder)
    assert grading and grading.leaks == ()


def test_a_grading_from_before_the_leak_check_says_so(
    leaking: Interview,
    run: Run,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run("grade", Grader()) == 0
    file = leaking.folder / GRADING_FILE
    old = json.loads(file.read_text("utf-8"))
    del old["leaks"]
    file.write_text(json.dumps(old), "utf-8")
    client = Grader()
    assert run("gate", client) == 0
    assert client.asked == [] and saved_scores(leaking.folder).leaks is None
    assert "Not checked: whether the interviewer gave answers away.\n" in capsys.readouterr().out

    # If some of it is graded again, the check is made too.
    change(leaking.folder, bad_quote)
    client = Grader()
    assert run("gate", client) == 0
    assert len(client.asked) == 3 and "Claude calls that follow: 3," in capsys.readouterr().out
    assert saved_scores(leaking.folder).leaks == ()


@pytest.mark.parametrize(
    "error", [ModelError("no answer"), CapReached("the cap is reached"), CountsBusy("busy")]
)
def test_a_leak_check_that_fails_takes_nothing_from_the_scores(
    leaking: Interview,
    run: Run,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    error: Exception,
) -> None:
    assert run("grade", LeakFinder(error)) == 0
    output = capsys.readouterr().out
    assert f"The leak check failed: {error}\n" in output and "Not finished" not in output
    (event,) = events(settings, "grade.leaks")
    assert (event["level"], event["leaks"], event["error"]) == ("ERROR", None, type(error).__name__)
    assert run("gate", Grader()) == 0
    before = saved_scores(leaking.folder)
    assert before.leaks is None and before.cross_check and not before.provisional
    assert "To check only that, run `interviewer grade`" in capsys.readouterr().out

    # Only the check is made again, and then never more.
    for calls in (1, 0):
        client = LeakFinder(leaks(("A-c1", 1, "it caches it")))
        assert run("grade", client) == 0
        assert (len(client.about_leaks), client.asked) == (calls, [])
    assert run("gate", Grader()) == 0
    after = saved_scores(leaking.folder)
    assert after.leaks == (LeakFlag(claim_id="A-c1", turn=1),)
    assert after.model_copy(update={"leaks": None}) == before


def test_a_leak_check_that_fails_in_a_regrade_leaves_final_scores(
    leaking: Interview,
    run: Run,  # noqa: F811
) -> None:
    assert run("grade", LeakFinder(ModelError("no answer"))) == 0
    change(leaking.folder, bad_quote)
    assert run("gate", LeakFinder(ModelError("no answer"))) == 0
    scores = saved_scores(leaking.folder)
    assert not scores.provisional and scores.leaks is None and len(scores.claims) == 3


@pytest.mark.parametrize(
    ("bad", "problem"),
    [
        ({"claim_id": "B-c1"}, "there is no statement B-c1"),
        ({"turn": 2}, "turn 2 is not one of the interviewer's"),
        ({"turn": 3}, "turn 3 is after all that the person said about A-c1"),
        ({"quote": "it stores it"}, "its words are not in turn 1 like that"),
        ({"quote": ""}, "its words are not in turn 1 like that"),
    ],
)
def test_the_gate_does_not_flag_a_stored_leak_that_is_not_there(
    leaking: Interview,
    run: Run,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    bad: dict[str, Any],
    problem: str,
) -> None:
    assert run("grade", LeakFinder(leaks(("A-c1", 1, "it caches it")))) == 0
    file = leaking.folder / GRADING_FILE
    grading = json.loads(file.read_text("utf-8"))
    grading["leaks"].append(grading["leaks"][0] | bad)
    file.write_text(json.dumps(grading), "utf-8")
    assert run("gate", Grader()) == 0
    scores = saved_scores(leaking.folder)
    assert scores.leaks is None and not scores.provisional
    assert f"cannot be used: leak 2: {problem}" in capsys.readouterr().out
    assert len(events(settings, "gate.leaks_unusable")) == 1
    client = LeakFinder(leaks())
    assert run("grade", client) == 0
    assert len(client.about_leaks) == 1 and client.asked == []


def _with_leaks(folder: Path, stored: Any, **changes: Any) -> None:
    file = folder / GRADING_FILE
    grading = json.loads(file.read_text("utf-8")) | {"leaks": stored} | changes
    file.write_text(json.dumps(grading), "utf-8")


@pytest.mark.parametrize(
    ("stored", "problem"),
    [
        ([{"claim_id": "A-c1", "turn": 1}], "quote: Field required"),
        ([{"claim_id": "A-c1", "turn": "1", "quote": "it"}], "turn: Input should be"),
        ("none", "leaks: Input should be"),
    ],
)
def test_leaks_that_cannot_be_read_take_nothing_from_the_scores(
    leaking: Interview,
    run: Run,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    stored: Any,
    problem: str,
) -> None:
    assert run("grade", LeakFinder(leaks())) == 0
    assert run("gate", Grader()) == 0
    before = saved_scores(leaking.folder)
    _with_leaks(leaking.folder, stored)
    capsys.readouterr()
    assert run("gate", Grader()) == 0
    scores = saved_scores(leaking.folder)
    assert not scores.provisional and scores == before.model_copy(update={"leaks": None})
    output = capsys.readouterr().out
    assert "cannot be used: it is damaged:" in output and problem in output
    # Only the check is made again.
    client = LeakFinder(leaks())
    assert run("grade", client) == 0
    assert len(client.about_leaks) == 1 and client.asked == []
    assert run("gate", Grader()) == 0
    assert saved_scores(leaking.folder) == before


def test_other_damage_is_still_refused_beside_damaged_leaks(
    leaking: Interview,
    run: Run,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run("grade", LeakFinder(leaks())) == 0
    _with_leaks(leaking.folder, "none", runs=0)
    for command in ("gate", "grade"):
        assert run(command, Grader()) == 1
        assert "runs: Input should be greater than 0" in capsys.readouterr().err
    assert not (leaking.folder / SCORES_FILE).exists()


def test_a_leaking_question_that_got_no_answer_is_flagged(
    interview: Interview,  # noqa: F811
    run: Run,  # noqa: F811
) -> None:
    interview.add_move(Move("A", "A-c1", "test"))
    say(interview, "interviewer", "It caches it in memory, right?")
    silence(interview)
    say(interview, "interviewer", "Well, it is in memory. Bye!")
    interview.finish("user")
    # What came after the silence is no leak.
    client = LeakFinder(leaks(("A-c1", 4, "in memory")), leaks(("A-c1", 1, "caches it in memory")))
    assert run("grade", client) == 0
    assert "Statement A-c1" in client.about_leaks[0] and "turn 4" not in client.about_leaks[0]
    assert "turn 4 is after all" in client.about_leaks[1]
    assert run("gate", Grader()) == 0
    assert saved_scores(interview.folder).leaks == (LeakFlag(claim_id="A-c1", turn=1),)


def test_an_evasive_interview_is_flagged(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask(interview, "A-c1", "It caches it.")
    for claim_id in ("A-c2", "B-c1", "B-c2"):
        ask(interview, claim_id)
        silence(interview)
    interview.finish("user")
    assert grade(Grader()) == 0
    assert main(["gate", str(interview.folder)]) == 0
    evasion = saved_scores(interview.folder).evasion
    assert evasion == Evasion(flagged=True, not_answered=("A-c2", "B-c1", "B-c2"), share=0.75)
    assert "Often not answered: 3 of 4 claims, A-c2, B-c1, B-c2\n" in capsys.readouterr().out
    (event,) = events(settings, "gate.evasion")
    assert (event["not_answered"], event["claims"]) == (3, 4)


@pytest.mark.parametrize(
    ("grades", "flagged"),
    [
        ([], False),
        (["Not answered"] * 2, False),  # too few to be a pattern
        (["Not answered"] * 3, True),
        (["Not answered"] * 3 + ["Met"] * 9, True),
        (["Not answered"] * 3 + ["Met"] * 10, False),
        (["Not met"] * 12, False),  # "I don't know" is an answer
    ],
)
def test_what_counts_as_a_pattern(
    interview: Interview,  # noqa: F811
    grades: list[Grade],
    flagged: bool,
) -> None:
    ids = [claim.id for _, topic in interview.tree.walk() for claim in topic.claims]
    claims = [combined(id_, given) for id_, given in zip(ids, grades, strict=False)]
    assert len(claims) == len(grades)
    assert scores_of(interview, *claims).evasion.flagged == flagged
