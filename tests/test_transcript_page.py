"""``transcript.html``: all that was said, with the turn numbers that the audit files name."""

import re
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path

import pytest
from test_audit import rows
from test_gate import talk  # noqa: F401
from test_grader import Grade as RunGrader
from test_grader import Grader, ask, grade, say  # noqa: F401
from test_interview_store import (  # noqa: F401
    ANSWER,
    START,
    events,
    interview,
    models,
    settings,
    workspace,
)

from interviewer.audit import AUDIT_FILES, CLAIMS_FILE
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.gate import SCORES_FILE, run_gate
from interviewer.interview_store import Interview, InterviewError
from interviewer.policy import Move
from interviewer.report import REPORT_FILE
from interviewer.scoring_inputs import GRADING_FILE
from interviewer.summaries import save
from interviewer.transcript_page import PAGE_FILE, transcript_page


def shown(page: str) -> list[tuple[str, str, str, str]]:
    """Of each turn: its class, its number, its line at the top without tags, and the rest."""
    turns = re.findall(
        r'<section class="(\w+)" id="turn-(\d+)"><a class="number" href="#turn-\2">\2</a>'
        r"<div><h2>(.*?)</h2>(.*?)</div></section>",
        page,
        re.DOTALL,
    )
    assert len(turns) == page.count("<section ")
    return [(who, number, re.sub("<.*?>", "", top), rest) for who, number, top, rest in turns]


def test_every_turn_is_there_with_its_number(talk: Interview) -> None:  # noqa: F811
    turns = shown(transcript_page(talk))
    assert [(number, top) for _, number, top, _ in turns] == [
        ("1", "Interviewer 0:00 · Question about A-c1"),
        ("2", "You 0:00"),
        ("3", "Interviewer 0:00 · Follow up"),
        ("4", "You 0:00"),
        ("5", "Interviewer 0:00 · Question about B-c2"),
        ("6", "Interviewer 0:00 · Silence prompt"),
        ("7", "No answer 0:00"),
        ("8", "Interviewer 0:00 · Question about A-c3"),
        ("9", "You 0:00"),
    ]
    assert [who for who, *_ in turns] == [turn.speaker for turn in talk.turns]
    assert [rest for *_, rest in turns] == [
        f"<p>{turn.text}</p>" if turn.text else "" for turn in talk.turns
    ]


def test_the_numbers_are_those_of_the_audit_file(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask(talk, "B-c1")  # left open
    talk.finish("user")
    assert grade(Grader()) == 0
    assert main(["gate", str(talk.folder)]) == 0
    assert f"{PAGE_FILE}, in the same folder" in capsys.readouterr().out
    turns = shown((talk.folder / PAGE_FILE).read_text("utf-8"))
    questions = {
        top.partition("Question about ")[2]: number for _, number, top, _ in turns if "about" in top
    }
    answers = {number for who, number, *_ in turns if who == "user"}
    claims = [row for row in rows(talk.folder, CLAIMS_FILE) if row["question_turn"]]
    assert questions == {row["claim_id"]: row["question_turn"] for row in claims}
    assert len(claims) == 4
    named = [turn for row in claims for turn in row["answer_turns"].split("; ") if turn]
    assert sorted(named) == sorted(answers)

    (event,) = events(settings, "transcript.written")
    assert (event["file"], event["turns"]) == (PAGE_FILE, 10)


def test_an_interruption_is_marked_where_it_was(interview: Interview) -> None:  # noqa: F811
    ask(interview, "A-c1")
    say(interview, "user", "It caches it.")
    say(interview, "interviewer", "And why is that?", cut=7)
    say(interview, "interviewer", "Why?", cut=0)
    *_, second, third = shown(transcript_page(interview))
    assert second[3] == '<p>And why</p><p class="cut">Interrupted here</p>'
    assert third[3] == '<p class="cut">Interrupted here</p>'


def test_what_was_not_spoken_of_a_whole_question_is_shown_as_such(
    interview: Interview,  # noqa: F811
) -> None:
    ask(interview, "A-c1")
    now = datetime.now(UTC)
    interview.add_turn("user", "I know!", now, now, previous_cut_at=3)
    question, answer = shown(transcript_page(interview))
    text = interview.turns[0].text
    cut = '<p class="cut">Interrupted here. The rest was only on the screen:</p>'
    assert question[3] == f"<p>{text[:3]}</p>{cut}<p>{text[3:].strip()}</p>"
    assert "about A-c1" in question[2]  # it counts as asked
    assert answer[3] == "<p>I know!</p>"


def test_a_question_that_was_cut_off_is_not_the_one_about_the_claim(
    interview: Interview,  # noqa: F811
) -> None:
    ask(interview, "A-c1", "It caches it.")
    interview.add_move(Move("B", "B-c1", "test"))
    say(interview, "interviewer", "What ab", cut=7)
    say(interview, "interviewer", "What about it?")
    say(interview, "interviewer", "Thank you.")
    tops = [top for _, _, top, _ in shown(transcript_page(interview))]
    assert ["about B-c1" in top for top in tops] == [False, False, False, True, False]


def test_what_was_said_is_only_text(interview: Interview) -> None:  # noqa: F811
    ask(interview, "A-c1", '<script>alert("&amp;")</script>', ANSWER)
    page = transcript_page(interview)
    assert "<script" not in page
    texts = [unescape(rest) for *_, rest in shown(page)]
    assert texts[1] == '<p><script>alert("&amp;")</script></p>'
    assert texts[3] == f"<p>{ANSWER}</p>"


def test_the_time_is_since_the_first_turn(interview: Interview) -> None:  # noqa: F811
    ask(interview, "A-c1")
    for seconds in (65.9, 3725, -5):  # the clock can be set back
        start = START + timedelta(seconds=seconds)
        interview.add_turn("user", "Hm.", start, start)
    tops = [top for _, _, top, _ in shown(transcript_page(interview))]
    assert tops[1:] == ["You 1:05", "You 62:05", "You 0:00"]


def test_an_interview_without_a_turn_has_a_page(interview: Interview) -> None:  # noqa: F811
    assert shown(transcript_page(interview)) == []


def test_the_page_is_also_there_without_scores(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    for _ in range(2):  # the policy never does that
        ask(interview, "A-c1", "It caches it.")
    interview.finish("user")
    assert grade(Grader()) == 0
    assert run_gate(interview.folder).scores is None
    page = (interview.folder / PAGE_FILE).read_text("utf-8")
    assert len(shown(page)) == 4


def test_a_page_from_before_goes_with_the_scores(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    run_gate(talk.folder)
    (talk.folder / GRADING_FILE).unlink()
    with pytest.raises(InterviewError, match="is not graded yet"):
        run_gate(talk.folder)
    assert not (talk.folder / PAGE_FILE).exists()


def test_the_scores_are_saved_after_the_page_and_before_the_report(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    saved = []

    def noted(text: str, file: Path) -> None:
        saved.append(file.name)
        save(text, file)

    monkeypatch.setattr("interviewer.gate.save", noted)
    run_gate(talk.folder)
    assert saved == [*AUDIT_FILES, PAGE_FILE, SCORES_FILE, REPORT_FILE]
