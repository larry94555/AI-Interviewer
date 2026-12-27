import json
from pathlib import Path
from typing import Any

import pytest

from interviewer.cli import main
from interviewer.score import (
    Grade,
    GradesError,
    load_grades,
    mastery_score,
    reported_mastery,
    reported_reach,
    topic_scores,
)
from interviewer.tree import TopicTree

SOURCE = {"file": "a.md", "page": 1}


def _topic(id_: str, *subtopics: dict[str, Any]) -> dict[str, Any]:
    claims = [
        {"id": f"{id_}-c{n}", "text": "It is so.", "source": SOURCE, "difficulty": "easy"}
        for n in range(1, 6)
    ]
    return {"id": id_, "title": f"About {id_}", "claims": claims, "subtopics": list(subtopics)}


def _tree(*topics: dict[str, Any], shares: list[float] | None = None) -> TopicTree:
    return TopicTree.model_validate_json(json.dumps({"topics": topics, "level_shares": shares}))


def _example_tree(letters: str = "ABCD", core: float = 75) -> TopicTree:
    """The content of Larry's worked examples: main topics with 4 subtopics each, 2 levels."""
    topics = [_topic(a, *[_topic(f"{a}.{n}") for n in range(1, 5)]) for a in letters]
    return _tree(*topics, shares=[core, 100 - core])


def _all(grade: Grade, *topics: str) -> dict[str, Grade]:
    return {f"{topic}-c{n}": grade for topic in topics for n in range(1, 6)}


def _branch(letter: str) -> list[str]:
    return [letter, *[f"{letter}.{n}" for n in range(1, 5)]]


def _mastery(tree: TopicTree, grades: dict[str, Grade]) -> float:
    return mastery_score(topic_scores(tree, grades))


def _save(folder: Path, name: str, text: str) -> Path:
    file = folder / name
    file.write_text(text, encoding="utf-8-sig")  # as Windows PowerShell 5.1 saves it
    return file


def _logged(folder: Path) -> list[dict[str, Any]]:
    log_file = folder / "ai-interviewer-data" / "logs" / "interviewer.log"
    return [json.loads(line) for line in log_file.read_text("utf-8").splitlines()]


# Larry's worked examples, numbered as in planning/Goal.md. Example 3 is the next test.
EXAMPLES: dict[int, tuple[TopicTree, dict[str, Grade], float]] = {
    1: (_example_tree(core=25), _all("Met", *"ABCD"), 25),
    2: (_example_tree(), _all("Met", *_branch("A")), 25),
    4: (_example_tree(), _all("Met", "A", "B"), 37.5),
    5: (_example_tree("AB"), _all("Not met", "A") | _all("Met", "A.1", "A.2"), 6.25),
    6: (_example_tree(), _all("Met", *"ABCD", *_branch("A")), 81.25),
    # 90% of D's level 2: three subtopics in full and 3 of the 5 claims of the fourth.
    7: (
        _example_tree(),
        _all("Met", *_branch("A"), *_branch("B"), *_branch("C"), *_branch("D"))
        | {"D.4-c4": "Not met", "D.4-c5": "Not met"},
        99.375,
    ),
}


@pytest.mark.parametrize("number", EXAMPLES)
def test_worked_example(number: int) -> None:
    tree, grades, expected = EXAMPLES[number]
    assert _mastery(tree, grades) == pytest.approx(expected, abs=1e-9)


def test_worked_example_3_is_not_possible(tmp_path: Path) -> None:
    """Knowing the subtopics but none of their details: a subtopic is made of its details."""
    tree = _example_tree()
    subtopics = [f"{letter}.{n}" for letter in "ABCD" for n in range(1, 5)]
    # Stating that a subtopic is known, apart from its details, is refused.
    claimed = _all("Met", *"ABCD") | _all("Not met", *subtopics) | {"A.1": "Met"}
    with pytest.raises(GradesError, match=r"A\.1 is a topic, and only its claims can be graded"):
        load_grades(_save(tmp_path, "grades.json", json.dumps(claimed)), tree)
    # With none of the details known, no subtopic is known either.
    del claimed["A.1"]
    scores = topic_scores(tree, claimed)
    assert {score.score for score in scores if score.weight.level == 2} == {0}
    assert mastery_score(scores) == pytest.approx(75)


def test_larrys_example_of_topics_inside_subtopics() -> None:
    """A has subtopics A.1 to A.6, and only A.1 and A.2 have subtopics of their own (3 each)."""
    deep = [_topic(f"A.{n}", *[_topic(f"A.{n}.{m}") for m in (1, 2, 3)]) for n in (1, 2)]
    tree = _tree(_topic("A", *deep, *[_topic(f"A.{n}") for n in (3, 4, 5, 6)]))
    upper = _all("Met", "A", *[f"A.{n}" for n in range(1, 7)])
    details = [f"A.{n}.{m}" for n in (1, 2) for m in (1, 2, 3)]
    # Without the details 100 is out of reach: they hold two sixths of level 3's 7 points.
    assert _mastery(tree, upper) == pytest.approx(100 - 7 * 2 / 6)
    # One of the six details passed. Failed or never reached, the others give nothing.
    one = upper | _all("Met", "A.1.1")
    assert _mastery(tree, one) == pytest.approx(100 - 7 * 2 / 6 * 5 / 6)
    assert _mastery(tree, one | _all("Not met", *details[1:])) == _mastery(tree, one)
    assert _mastery(tree, upper | _all("Met", *details)) == pytest.approx(100)


@pytest.mark.parametrize(
    ("grades", "score"),
    [
        ([], 0),
        (["Met"], 1),  # claims that were not asked do not count against the topic
        (["Met", "Partially met", "Not met"], 0.5),
        (["Met", "Met", "Met", "Met", "Not met"], 0.8),
        (["Met", "Not answered", "Not answered", "Met"], 0.5),  # skipped ones count as wrong
        (["Not answered", "Not answered"], 0),
    ],
)
def test_a_topic_score_is_the_average_of_its_asked_claims(
    grades: list[Grade], score: float
) -> None:
    given = {f"A-c{n}": grade for n, grade in enumerate(grades, start=1)}
    [topic] = topic_scores(_tree(_topic("A")), given)
    assert topic.score == score
    assert topic.asked == len(grades)
    assert topic.reached == (topic.asked > 0)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('{"A-c1": "met"}', "A-c1: Input should be 'Met', 'Partially met', 'Not met' or"),
        ('{"A-c1": 1}', "A-c1: Input should be 'Met'"),
        ("[]", "the file: Input should be"),
        ("{", "does not hold grades: Expecting property name"),
        ("[" * 100_000, "does not hold grades: "),
        ('{"A-c1": "Met", "A-c1": "Not met"}', "A-c1 is in it 2 times"),
        ('{"A-c9": "Met"}', "do not fit the topic tree:\n  A-c9 is not a claim in the tree$"),
        ('{"B-c1": "Met"}', "B-c1 is the id of 2 claims in the tree"),
        (json.dumps({f"X-c{n}": "Met" for n in range(7)}), r"X-c4 is not .*\n  and 2 more$"),
    ],
)
def test_grades_that_cannot_be_used_are_refused(tmp_path: Path, text: str, message: str) -> None:
    tree = _tree(_topic("A"), _topic("B"), _topic("B"))
    with pytest.raises(GradesError, match=message):
        load_grades(_save(tmp_path, "grades.json", text), tree)


@pytest.mark.parametrize(
    ("grades", "message"),
    [
        ({"A-c1": "met"}, "A-c1 has the unknown grade 'met'"),
        ({"A-c9": "Met"}, "A-c9 is not a claim in the tree"),
        ({"A": "Met"}, "A is a topic"),
        ({"B-c1": "Met"}, "B-c1 is the id of 2 claims in the tree"),
    ],
)
def test_grades_that_come_from_no_file_are_checked_too(grades: Any, message: str) -> None:
    with pytest.raises(GradesError, match=message):
        topic_scores(_tree(_topic("A"), _topic("B"), _topic("B")), grades)


def test_100_is_only_reported_for_full_mastery_and_full_reach() -> None:
    """A tree that keeps the shape rules, where the smallest topic is worth 0.002 points."""

    def branch(id_: str, level: int) -> dict[str, Any]:
        below = [branch(f"{id_}.1", level + 1)] if level < 4 else []
        others = [_topic(f"{id_}.{n}") for n in range(2, 9)] if level < 4 else []
        return _topic(id_, *below, *others)

    tree = _tree(branch("A", 1), _topic("B"), _topic("C"))
    grades = _all("Met", *[topic.id for _, topic in tree.walk()])
    assert reported_mastery(topic_scores(tree, grades)) == 100
    assert reported_reach(topic_scores(tree, grades)) == 100
    for n in range(1, 6):
        del grades[f"A.1.1.1-c{n}"]
    scores = topic_scores(tree, grades)
    assert mastery_score(scores) == pytest.approx(99.998046875)
    assert reported_mastery(scores) == 99.99
    assert reported_mastery(scores, decimals=4) == 99.998
    assert reported_reach(scores) == 99.99  # the topic without grades was not reached


def test_grades_files_that_cannot_be_read_are_refused(tmp_path: Path) -> None:
    file = tmp_path / "grades.json"
    with pytest.raises(GradesError, match="cannot read .*grades.json: No such file"):
        load_grades(file, _tree(_topic("A")))
    file.write_bytes(b"\xff\xfe{")
    with pytest.raises(GradesError, match="not saved as UTF-8"):
        load_grades(file, _tree(_topic("A")))


def test_score_prints_every_topic_and_the_mastery_score(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree = _tree(_topic("A", _topic("A.1"), _topic("A.2")), _topic("B"))
    grades = _all("Met", "A") | {"A.1-c1": "Met", "A.1-c2": "Partially met"}
    grades |= {"A.1-c3": "Not answered", "A.2-c1": "Not answered"}
    tree_file = _save(tmp_path, "topics.json", tree.model_dump_json())
    grades_file = _save(tmp_path, "grades.json", json.dumps(grades))
    assert main(["score", str(tree_file), str(grades_file)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "  Points   Score    Earned         Asked  Accuracy  Topic",
        " 40.0000  100.00   40.0000        5 of 5    100.00  A About A",
        "  5.0000   50.00    2.5000        3 of 5     72.65    A.1 About A.1",
        "  5.0000    0.00    0.0000        1 of 5     65.22    A.2 About A.2",
        " 50.0000    0.00    0.0000   not reached         -  B About B",
        "100.0000           42.5000                          Total",
        "Mastery Score: 42.50",
        "Accuracy Score: 93.79",
        "Weight reached: 50.00 of 100 points (3 of 4 topics)",
        "Scoring rule: skipped-is-wrong",
        "Accuracy settings: within 10 points, method dirichlet-multinomial, priors v2, "
        "calibration v2",
    ]
    loaded, _, end = _logged(tmp_path)[-3:]
    assert (loaded["event"], loaded["grades"]) == ("grades.loaded", 9)
    assert (end["event"], end["topics"], end["mastery"]) == ("score.end", 4, 42.5)
    assert (end["reached"], end["weight_reached"], end["accuracy"]) == (3, 50, 93.7869)
    assert end["snapshot"] == {
        "rule": "skipped-is-wrong",
        "method": "dirichlet-multinomial",
        "priors": "v2",
        "calibration": "v2",
        "delta": 10,
    }


def test_the_mastery_score_is_rounded_half_up(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    grades = _all("Not met", "A.1") | {"A.1-c1": "Met", "A.1-c2": "Met"}
    tree_file = _save(tmp_path, "topics.json", _example_tree().model_dump_json())
    grades_file = _save(tmp_path, "grades.json", json.dumps(grades))
    assert main(["score", str(tree_file), str(grades_file)]) == 0
    output = capsys.readouterr().out
    assert " 0.6250                          Total\nMastery Score: 0.63\n" in output


def test_score_stops_at_grades_that_do_not_fit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree_file = _save(tmp_path, "topics.json", _tree(_topic("A")).model_dump_json())
    grades_file = _save(tmp_path, "grades.json", '{"A": "Met"}')
    assert main(["score", str(tree_file), str(grades_file)]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "A is a topic, and only its claims can be graded" in output.err
    assert _logged(tmp_path)[-1]["event"] == "grades.load_error"
