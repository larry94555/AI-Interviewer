"""``report.md``: the numbers of ``scores.json`` with all that the person needs to judge them."""

import json
from pathlib import Path

import pytest
from test_final_scores import combined
from test_gate import talk  # noqa: F401
from test_grader import Grade as RunGrader
from test_grader import Grader, ask, grade, graded, silence  # noqa: F401
from test_interview_store import (  # noqa: F401
    events,
    interview,
    models,
    settings,
    workspace,
)

from interviewer.audit import ACCURACY_FORMULA, MASTERY_FORMULA
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.final_scores import Check, FinalScores, LeakFlag, final_scores
from interviewer.gate import SCORES_FILE, run_gate
from interviewer.interview_store import Interview, InterviewError
from interviewer.report import REPORT_FILE, report
from interviewer.results import read_report
from interviewer.scoring_inputs import GRADING_FILE, INPUTS_FILE
from interviewer.summaries import save


def written(folder: Path) -> str:
    return (folder / REPORT_FILE).read_text("utf-8")


def cells(text: str, heading: str) -> list[list[str]]:
    """The rows of the first table after this heading, without its own heading."""
    table = text.split(f"## {heading}\n\n")[1].split("| --- |\n")[1].split("\n\n")[0]
    return [line.strip("| ").split(" | ") for line in table.splitlines()]


def test_the_report_has_the_scores_the_topics_and_the_checks(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask(talk, "B-c1")  # left open
    talk.finish("user")
    assert grade(Grader()) == 0
    assert main(["gate", str(talk.folder)]) == 0
    assert f"To read the results: {REPORT_FILE}" in capsys.readouterr().out
    text = written(talk.folder)
    scores = FinalScores.model_validate_json((talk.folder / SCORES_FILE).read_bytes())
    assert "PROVISIONAL" not in text and "look at these yourself" not in text

    stated = scores.cross_check
    assert stated
    assert cells(text, "Scores") == [
        [
            f"**{name} Score**",
            f"**{score:.2f}**",
            f"{claude:.2f}",
            f"{difference:+.2f}",
        ]
        for name, score, claude, difference in (
            ("Mastery", scores.mastery, stated.mastery, stated.mastery_difference),
            ("Accuracy", scores.accuracy, stated.accuracy, stated.accuracy_difference),
        )
    ]
    assert f"Weight reached: {scores.weight_reached:.2f} of 100 points, in 2 of" in text
    assert "Grading confidence: 100.00% agreement" in text and "for 0 of 2 claims" in text
    assert "Claim B-c1 counts as not asked" in text

    topics = {row[0].split(" ")[0]: row[1:] for row in cells(text, "Topics")}
    assert list(topics) == [topic.topic_id for topic in scores.topics]
    for topic in scores.topics:
        points, asked, score, sure = topics[topic.topic_id]
        assert (points, score) == (f"{topic.points:.2f}", f"{100 * topic.score:.2f}")
        if topic.accuracy:
            assert asked == f"{topic.asked} of {topic.pool_size}"
            assert float(sure) == pytest.approx(100 * topic.accuracy.chance, abs=0.01)
        else:
            assert (asked, score, sure) == ("not reached", "0.00", "-")
    assert topics["A"][1].startswith("2 of ") and topics["B"][2] == "0.00"

    assert ["quotes", "9", "0"] in cells(text, "Checks")
    assert "No problems were found." in text
    (event,) = events(settings, "report.written")
    assert event["file"].endswith(REPORT_FILE)


def test_the_formulas_are_those_of_the_readme(talk: Interview) -> None:  # noqa: F811
    readme = (Path(__file__).parents[1] / "README.md").read_text("utf-8")
    text = report(talk, final_scores(talk, [], None, None), [])
    for formula in (MASTERY_FORMULA, ACCURACY_FORMULA):
        assert f"```\n{formula}\n```" in readme
        assert f"```\n{formula}\n```" in text


def test_provisional_scores_say_so_and_name_each_problem(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    file = talk.folder / INPUTS_FILE
    first, *rest = file.read_text("utf-8").splitlines()
    wrong = json.loads(first) | {"claim_id": "<b>|*x*"}
    file.write_text("\n".join([json.dumps(wrong), *rest]), "utf-8")
    result = run_gate(talk.folder)
    assert result.scores and result.scores.provisional
    text = written(talk.folder)
    assert "**These scores are PROVISIONAL**" in text
    assert "Problems: 2" in text
    assert r"- **ids**, line 1, claim \<b\>\|\*x\*, run 1: the topic tree has no claim" in text
    assert "- **runs**, claim A-c1: claim A-c1 needs one valid record" in text


def test_what_makes_the_interview_less_reliable_is_flagged(
    interview: Interview,  # noqa: F811
) -> None:
    for claim_id in ("A-c1", "A-c2", "B-c1", "B-c2"):
        ask(interview, claim_id, "Hm.")
    claims = [
        combined("A-c1", "Met", "Not met", "Partially met"),
        *(
            combined(claim_id, "Not answered", "Not answered", "Not answered")
            for claim_id in ("A-c2", "B-c1", "B-c2")
        ),
    ]
    scores = final_scores(interview, claims, None, None, leaks=[])
    leaks = (LeakFlag(claim_id="A-c2", turn=5),)
    text = report(interview, scores.model_copy(update={"leaks": leaks}), [])
    assert "**Often not answered:** 3 of 4 claims, A-c2, B-c1, B-c2." in text
    assert "**Given away:** claim A-c2, by the interviewer in [turn 5](transcript.html#turn-5)" in (
        text
    )
    assert "**No majority:** claim A-c1 was graded Met, Not met, Partially met." in text
    assert "It counts as Partially met, the middle one." in text
    assert "no majority for 1 of " in text
    assert "There are no scores of Claude to compare with." in text
    assert "Not checked" not in text
    assert "**Not checked:** whether" in report(
        interview, scores.model_copy(update={"leaks": None}), []
    )


def test_nothing_asked_is_a_report_too(interview: Interview) -> None:  # noqa: F811
    text = report(
        interview, final_scores(interview, [], None, None, leaks=[]), [Check("end", 1, 0)]
    )
    assert [row[1] for row in cells(text, "Scores")] == ["**0.00**", "**0.00**"]
    assert "Weight reached: 0.00 of 100 points, in 0 of" in text
    assert "Grading confidence: not known" in text
    assert "to compare" not in text


def test_titles_are_only_text(interview: Interview) -> None:  # noqa: F811
    topic = interview.tree.topics[0]
    strange = topic.model_copy(update={"title": "a | b\n\n# <i>[x](y)</i> `c` \\"})
    interview.tree = interview.tree.model_copy(
        update={"topics": [strange, *interview.tree.topics[1:]]}
    )
    text = report(interview, final_scores(interview, [], None, None), [])
    assert r"| A a \| b \# \<i\>\[x\](y)\</i\> \`c\` \\ | " in text


def test_without_scores_the_report_says_why(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    for _ in range(2):  # the policy never does that
        ask(interview, "A-c1", "It caches it.")
    interview.finish("user")
    assert grade(Grader()) == 0
    assert run_gate(interview.folder).scores is None
    text = written(interview.folder)
    assert "**There are no scores**" in text and "Mastery" not in text
    assert "- **policy**: the policy log has more than one move for: A-c1" in text


def test_a_report_from_before_goes_with_the_scores(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    run_gate(talk.folder)

    def interrupted(*_: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("interviewer.gate.save", interrupted)
        with pytest.raises(KeyboardInterrupt):
            run_gate(talk.folder)
    assert not (talk.folder / REPORT_FILE).exists()  # else the page would show an old one
    run_gate(talk.folder)
    (talk.folder / GRADING_FILE).unlink()
    with pytest.raises(InterviewError, match="is not graded yet"):
        run_gate(talk.folder)
    assert not (talk.folder / REPORT_FILE).exists()


@pytest.mark.parametrize("name", [SCORES_FILE, REPORT_FILE])
@pytest.mark.parametrize("before", [False, True])
def test_the_page_gets_no_report_until_the_results_are_complete(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    before: bool,
) -> None:
    """``name``: the file that is about to be written when Ctrl+C comes."""
    talk.finish("user")
    assert grade(Grader()) == 0
    if before:
        run_gate(talk.folder)
    folder = talk.folder

    def interrupted(text: str, file: Path) -> None:
        assert read_report(folder.parent, folder.name).report is None
        if file.name == name:
            raise KeyboardInterrupt
        save(text, file)

    with monkeypatch.context() as patch:
        patch.setattr("interviewer.gate.save", interrupted)
        with pytest.raises(KeyboardInterrupt):
            run_gate(folder)
    assert read_report(folder.parent, folder.name).report is None
    run_gate(folder)
    assert (folder / SCORES_FILE).exists()
    assert read_report(folder.parent, folder.name).report


def test_a_report_never_outlives_its_scores(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    run_gate(talk.folder)
    unlink = Path.unlink

    def watched(self: Path, missing_ok: bool = False) -> None:
        if self.name == SCORES_FILE:
            assert not (talk.folder / REPORT_FILE).exists()
        unlink(self, missing_ok)

    monkeypatch.setattr(Path, "unlink", watched)
    run_gate(talk.folder)
    (talk.folder / GRADING_FILE).unlink()
    with pytest.raises(InterviewError, match="is not graded yet"):
        run_gate(talk.folder)
