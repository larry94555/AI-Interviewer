"""The audit files: a spreadsheet gets the reported scores from them, and every number has its
reason."""

import csv
import math
import random
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, get_args

import pytest
from test_final_scores import combined
from test_gate import talk  # noqa: F401
from test_grader import Grade as RunGrader
from test_grader import Grader, ask, grade, graded, one_run, say, silence  # noqa: F401
from test_interview_store import (  # noqa: F401
    START,
    events,
    interview,
    models,
    settings,
    workspace,
)

from interviewer.accuracy import is_certain
from interviewer.audit import (
    ACCURACY_COLUMNS,
    ACCURACY_FILE,
    AUDIT_FILES,
    CHECKS_COLUMNS,
    CHECKS_FILE,
    CLAIMS_COLUMNS,
    CLAIMS_FILE,
    MASTERY_COLUMNS,
    MASTERY_FILE,
    _topic_rows,
    audit_files,
)
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.final_scores import Check, FinalScores, final_scores
from interviewer.gate import SCORES_FILE, run_gate
from interviewer.interview_store import TRANSCRIPT_FILE, Interview, InterviewError
from interviewer.policy import Move
from interviewer.score import Grade
from interviewer.scoring_inputs import GRADING_FILE, INPUTS_FILE, ScoringInput
from interviewer.summaries import save
from interviewer.tree import MainTopic, TopicTree, synthetic_tree

type Rows = list[dict[str, str]]


def rows(folder: Path, name: str) -> Rows:
    data = (folder / name).read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")  # else Excel shows the quotes with wrong letters
    return list(csv.DictReader(data.decode("utf-8-sig").splitlines()))


def claim_row(folder: Path, claim_id: str) -> dict[str, str]:
    (row,) = (row for row in rows(folder, CLAIMS_FILE) if row["claim_id"] == claim_id)
    return row


def saved_scores(folder: Path) -> FinalScores:
    return FinalScores.model_validate_json((folder / SCORES_FILE).read_bytes())


def check_like_a_spreadsheet(folder: Path) -> float:
    """COUNTIFS and SUMIFS over the claims, then SUMPRODUCT over the topics (T-5)."""
    claims, topics = rows(folder, CLAIMS_FILE), rows(folder, MASTERY_FILE)
    scores = saved_scores(folder)
    assert [topic["topic_id"] for topic in topics] == [topic.topic_id for topic in scores.topics]
    for topic in topics:
        own = [claim for claim in claims if claim["topic_id"] == topic["topic_id"]]
        asked = sum(claim["asked"] == "1" for claim in own)
        total = sum(float(claim["grade"]) for claim in own if claim["grade"])
        assert (len(own), asked) == (int(topic["pool_size"]), int(topic["asked"]))
        assert total == float(topic["sum_of_grades"])
        assert float(topic["score"]) == (total / asked if asked else 0)
        assert topic["weight_reason"] and topic["score_reason"]
    for claim in claims:
        assert claim["reason"] and (claim["grade"] != "") == (claim["asked"] == "1")
    assert math.fsum(float(topic["weight"]) for topic in topics) == pytest.approx(1)
    mastery = 100 * sum(float(topic["weight"]) * float(topic["score"]) for topic in topics)
    assert mastery == pytest.approx(scores.exact_mastery, abs=1e-9)
    # The formula in the README: MIN(IF(COUNTIF(H:H,1)=COUNT(H:H),100,99.99),ROUND(ROUND(...,8),2)).
    most = 100 if all(float(topic["score"]) == 1 for topic in topics) else 99.99
    assert min(most, math.floor(round(100 * mastery, 6) + 0.5) / 100) == scores.mastery
    _check_the_accuracy(folder, scores)
    return mastery


def _check_the_accuracy(folder: Path, scores: FinalScores) -> None:
    """SUMPRODUCT over the topics that were reached, divided by the SUM of their weights (T-5)."""
    first, *topics = rows(folder, ACCURACY_FILE)
    assert first.pop("topic_id").startswith("Method ") and not any(first.values())
    mastery = {row["topic_id"]: row for row in rows(folder, MASTERY_FILE)}
    reached = [topic_id for topic_id, row in mastery.items() if row["asked"] != "0"]
    assert [topic["topic_id"] for topic in topics] == reached
    for topic in topics:
        same = mastery[topic["topic_id"]]
        for name in ("weight", "weight_reason", "pool_size"):
            assert topic[name] == same[name]
        not_met, partial, met = (int(topic[name]) for name in ("n_not_met", "n_partial", "n_met"))
        assert not_met + partial + met == int(same["asked"])
        assert partial / 2 + met == float(same["sum_of_grades"])
        certain = is_certain(
            (not_met, partial, met), int(topic["pool_size"]), float(topic["delta"])
        )
        assert topic["certain"] == str(int(certain))
        assert all(topic.values())  # each number, and each reason
    weights = [float(topic["weight"]) for topic in topics]
    chances = [float(topic["calibrated_p"]) for topic in topics]
    accuracy = 100 * math.sumprod(weights, chances) / math.fsum(weights) if topics else 0
    assert accuracy == pytest.approx(scores.exact_accuracy, abs=1e-9)
    # The formula in the README: IF(...=0,0,MAX(0.01,MIN(IF(SUM(P:P)=COUNT(P:P),100,99.99),...))).
    most = 100 if all(topic["certain"] == "1" for topic in topics) else 99.99
    rounded = math.floor(round(100 * accuracy, 6) + 0.5) / 100
    assert (max(0.01, min(most, rounded)) if accuracy else 0) == scores.accuracy


def test_a_spreadsheet_gets_the_reported_mastery_from_the_files(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask(talk, "A-c2", "It caches it, I guess.")
    ask(talk, "B-c1")  # left open
    talk.finish("user")
    split = [graded(name, (2, "caches it")) for name in ("Met", "Partially met", "Not met")]
    assert grade(Grader(*split)) == 0
    assert main(["gate", str(talk.folder)]) == 0
    assert f"{', '.join(AUDIT_FILES)}, in the same folder" in capsys.readouterr().out
    assert check_like_a_spreadsheet(talk.folder) > 0

    claims = rows(talk.folder, CLAIMS_FILE)
    assert tuple(claims[0]) == CLAIMS_COLUMNS
    ids = [claim.id for _, topic in talk.tree.walk() for claim in topic.claims]
    assert [claim["claim_id"] for claim in claims] == ids
    assert tuple(rows(talk.folder, MASTERY_FILE)[0]) == MASTERY_COLUMNS

    first = claim_row(talk.folder, "A-c1")
    assert (first["asked"], first["grade"]) == ("1", "0.5")
    assert (first["question_turn"], first["answer_turns"]) == ("1", "2; 4")
    runs = saved_scores(talk.folder).claims[0].runs
    shown = ", ".join(f"run {number} {given}" for number, given in enumerate(runs, start=1))
    assert first["reason"] == (
        f"Partially met, which counts 0.5: {shown} (no majority, so the middle grade). "
        'Question turn 1, answer turns 2, 4: turn 2 "caches it"'
    )
    assert claim_row(talk.folder, "A-c2")["reason"] == (
        "Met, which counts 1: run 1 Met, run 2 Met, run 3 Met (all agree). "
        'Question turn 10, answer turn 11: turn 11 "caches it"'
    )
    silent = claim_row(talk.folder, "B-c2")
    assert (silent["asked"], silent["grade"], silent["answer_turns"]) == ("1", "0.0", "")
    assert silent["reason"] == (
        "Not answered, which counts 0: there was no answer. Question turn 5"
    )
    left_open = claim_row(talk.folder, "B-c1")
    assert (left_open["asked"], left_open["grade"], left_open["question_turn"]) == ("0", "", "12")
    assert "ended before it could be answered" in left_open["reason"]
    never = claim_row(talk.folder, "B-c3")
    assert list(never.values()) == ["B-c3", "B", "0", "", "", "", "Not asked"]

    (event,) = events(settings, "audit.written")
    assert event["files"] == list(AUDIT_FILES)
    assert "caches it" not in settings.log_file.read_text("utf-8")


def test_the_topics_say_how_their_numbers_came_about(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    ask(interview, "A-c1", "It caches it.")
    ask(interview, "A-c2")
    silence(interview)
    interview.finish("user")
    assert grade(Grader()) == 0
    run_gate(interview.folder)
    topics = {row["topic_id"]: row for row in rows(interview.folder, MASTERY_FILE)}
    assert topics["A"]["score_reason"] == (
        f"2 of its {topics['A']['pool_size']} claims asked: 1 Met, 0 Partially met, "
        "1 Not met or Not answered. 1 / 2 = 0.5"
    )
    assert float(topics["B"]["score"]) == 0
    assert topics["B"]["score_reason"].startswith("Not reached: none of its ")


def _importance(tree: TopicTree, *values: float) -> TopicTree:
    topics = tuple(
        topic.model_copy(update={"importance": value})
        for topic, value in zip(tree.topics, values, strict=False)
    )
    return tree.model_copy(update={"topics": topics + tree.topics[len(values) :]})


def _worked_out(reason: str) -> tuple[float, float]:
    """The sum in the reason without its notes, and the result that it states."""
    sum_, result = re.sub(r" \([^()]*[a-z][^()]*\)", "", reason).split(" = ")
    assert re.fullmatch(r"[0-9.+/() ×]+", sum_)
    return eval(sum_.replace("×", "*")), float(result.removesuffix(" of 100 points"))


@pytest.mark.parametrize("levels", [1, 2, 3, 4])
def test_the_reason_of_a_weight_works_out_to_the_weight(
    interview: Interview,  # noqa: F811
    levels: int,
) -> None:
    for seed in range(5):
        interview.tree = _importance(synthetic_tree(seed, levels), 2, 0.5)
        scores = final_scores(interview, [], START, None)
        for row in _topic_rows(interview.tree, scores):
            weight, reason = row[2], row[3]
            assert isinstance(weight, float) and isinstance(reason, str)
            worked_out, stated = _worked_out(reason)
            assert worked_out == pytest.approx(100 * weight)
            assert stated == pytest.approx(100 * weight, rel=1e-5)


def test_the_reason_of_a_weight_names_the_shares_and_the_topics(
    interview: Interview,  # noqa: F811
) -> None:
    def topic(id_: str, **more: Any) -> dict[str, Any]:
        return {"id": id_, "title": id_, "claims": (), **more}

    subtopics = tuple(topic(f"A.{number}") for number in (1, 2))
    main_topics = (topic("A", subtopics=subtopics), topic("B", importance=3.0))
    interview.tree = TopicTree(topics=tuple(MainTopic(**each) for each in main_topics))
    scores = final_scores(interview, [], START, None)
    assert [row[3] for row in _topic_rows(interview.tree, scores)] == [
        "80 (share of level 1) × 1/4 (importance of A) = 20 of 100 points",
        "20 (share of level 2) × 1/4 (importance of A) × 1/2 (subtopics of A) = 2.5 of 100 points",
        "20 (share of level 2) × 1/4 (importance of A) × 1/2 (subtopics of A) = 2.5 of 100 points",
        "(80 + 20) (shares of levels 1 to 2, as it has no subtopics) × 3/4 (importance of B) = "
        "75 of 100 points",
    ]


@pytest.mark.parametrize("seed", range(6))
def test_the_check_holds_for_any_interview(
    interview: Interview,  # noqa: F811
    seed: int,
) -> None:
    rng = random.Random(seed)
    tree = synthetic_tree(seed, 1 + seed % 4)
    interview.tree = _importance(tree, 3, 0.7)
    ids = [claim.id for _, topic in tree.walk() for claim in topic.claims]
    claims = []
    for claim_id in rng.sample(ids, min(30, len(ids))):
        ask(interview, claim_id, "x")
        given: Grade = rng.choice(get_args(Grade))
        move = len(interview.moves)
        claims.append(combined(claim_id, given, given, given).model_copy(update={"move": move}))
    scores = final_scores(interview, claims, START, None)
    records = [_record(interview, claim.claim_id, claim.grade) for claim in claims]
    _save(interview, scores, records)
    check_like_a_spreadsheet(interview.folder)


CHECKS = (Check("schema", 1, 0),)


def _save(interview: Interview, scores: FinalScores, records: list[ScoringInput]) -> None:  # noqa: F811
    for name, text in audit_files(interview, scores, records, CHECKS).items():
        (interview.folder / name).write_text(text, "utf-8")
    (interview.folder / SCORES_FILE).write_text(scores.model_dump_json(), "utf-8")


@pytest.mark.parametrize(("last", "mastery"), [("Met", 100), ("Not met", 99.99)])
def test_the_formula_keeps_100_for_full_mastery(
    interview: Interview,  # noqa: F811
    last: Grade,
    mastery: float,
) -> None:
    tree = synthetic_tree(1, 1)
    interview.tree = _importance(tree, *[100] * (len(tree.topics) - 1), 0.001)
    *others, final = (claim.id for _, topic in tree.walk() for claim in topic.claims)
    grades: dict[str, Grade] = {**{claim_id: "Met" for claim_id in others}, final: last}
    claims = []
    for claim_id, given in grades.items():
        ask(interview, claim_id, "x")
        claims.append(combined(claim_id, given))
    scores = final_scores(interview, claims, START, None)
    assert scores.mastery == mastery
    _save(interview, scores, [_record(interview, *item) for item in grades.items()])
    assert round(check_like_a_spreadsheet(interview.folder), 2) == 100


def _record(interview: Interview, claim_id: str, given: Grade) -> ScoringInput:  # noqa: F811
    move = next(move for move in interview.moves if move.claim_id == claim_id)
    return ScoringInput(
        interview=interview.folder.name,
        move=move.number,
        topic_id=move.topic_id,
        claim_id=claim_id,
        question_turn=move.turn,
        answer_turns=(move.turn + 1,),
        run=1,
        grade=given,
        evidence=(),
    )


def _accuracy_rows(interview: Interview, *claims: tuple[str, Grade]) -> Rows:  # noqa: F811
    for claim_id, _ in claims:
        ask(interview, claim_id, "x")
    scores = final_scores(interview, [combined(*claim) for claim in claims], START, None)
    _save(interview, scores, [_record(interview, *claim) for claim in claims])
    check_like_a_spreadsheet(interview.folder)
    return rows(interview.folder, ACCURACY_FILE)


def _with_settings(interview: Interview, **settings: Any) -> None:  # noqa: F811
    snapshot = interview.info.snapshot.model_copy(update=settings)
    interview.info = interview.info.model_copy(update={"snapshot": snapshot})


def test_the_accuracy_file_names_the_settings_and_says_where_its_numbers_are_from(
    interview: Interview,  # noqa: F811
) -> None:
    _with_settings(interview, priors="v2", calibration="v2")
    first, topic = _accuracy_rows(interview, ("A-c1", "Met"), ("A-c2", "Not answered"))
    assert tuple(topic) == ACCURACY_COLUMNS
    assert first["topic_id"] == (
        "Method dirichlet-multinomial, scoring rule skipped-is-wrong, priors v2, calibration v2, "
        "delta 10 points"
    )
    size = topic["pool_size"]
    assert (topic["n_not_met"], topic["n_partial"], topic["n_met"]) == ("1", "0", "1")
    assert topic["grades_reason"] == f"2 of its {size} claims asked: A-c1 Met, A-c2 Not answered"
    priors = (topic["prior_not_met"], topic["prior_partial"], topic["prior_met"])
    assert priors == ("0.8615", "0.4645", "0.6489")
    assert topic["prior_reason"] == "Priors v2 for level 1"
    raw, corrected = float(topic["raw_p"]), float(topic["calibrated_p"])
    assert raw != corrected
    assert topic["p_reason"] == (
        f"{raw:.6g} is the chance that all {size} claims would score within 10 points of the 2 "
        f"asked, and calibration v2 corrects it to {corrected:.6g}"
    )


def test_an_accuracy_without_fitted_priors_and_calibration_says_so(
    interview: Interview,  # noqa: F811
) -> None:
    _with_settings(interview, priors="uniform", calibration="none")
    _, topic = _accuracy_rows(interview, ("A-c1", "Met"))
    assert [topic[f"prior_{name}"] for name in ("not_met", "partial", "met")] == ["1.0"] * 3
    assert topic["prior_reason"] == (
        "Priors uniform have none for level 1, so every grade is equally likely"
    )
    assert topic["raw_p"] == topic["calibrated_p"]
    assert topic["p_reason"].endswith("of the 1 asked, without a calibration")


def test_a_certain_chance_says_why(interview: Interview) -> None:  # noqa: F811
    every = [claim.id for claim in interview.tree.topics[0].claims]
    grades: list[tuple[str, Grade]] = [(claim_id, "Met") for claim_id in every]
    _with_settings(interview, delta=100.0, calibration="none")
    _, all_asked, one_asked = _accuracy_rows(interview, *grades, ("B-c1", "Met"))
    assert all_asked["p_reason"] == "Certain: all its claims were asked"
    assert re.fullmatch(
        r"Certain: whatever the grades of its \d+ open claims, its score would change by at most "
        r"100 points",
        one_asked["p_reason"],
    )
    assert saved_scores(interview.folder).accuracy == 100


def test_with_nothing_reached_only_the_settings_are_there(
    interview: Interview,  # noqa: F811
) -> None:
    assert len(_accuracy_rows(interview)) == 1


def test_the_checks_are_there_with_each_problem(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    file = talk.folder / INPUTS_FILE
    file.write_text(file.read_text("utf-8").replace('"question_turn":1,', '"question_turn":3,', 1))
    result = run_gate(talk.folder)
    checks = rows(talk.folder, CHECKS_FILE)
    assert tuple(checks[0]) == CHECKS_COLUMNS
    counted = [(row["check"], row["passed"], row["failed"]) for row in checks if row["passed"]]
    assert counted == [(c.name, str(c.passed), str(c.failed)) for c in result.checks]
    assert all(row["reason"] for row in checks)
    question, runs = (row for row in checks if not row["passed"])
    assert list(question.values()) == [
        "question",
        "",
        "",
        "1",
        "A-c1",
        "1",
        "Problem: the question of move 1 is turn 1, not 3",
    ]
    assert [runs[name] for name in ("check", "line", "claim_id", "run")] == ["runs", "", "A-c1", ""]
    assert runs["reason"].startswith("Problem: claim A-c1 needs one valid record of each")


@pytest.mark.parametrize("claim_id", ["=1+1", "+1", "-1", "@SUM(A1)", " =1", "\\t=1", "＝1"])
def test_a_rejected_claim_id_is_never_a_formula(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    claim_id: str,
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    file = talk.folder / INPUTS_FILE
    text = file.read_text("utf-8")
    file.write_text(text.replace('"claim_id":"A-c1"', f'"claim_id":"{claim_id}"', 1), "utf-8")
    run_gate(talk.folder)
    problem = next(row for row in rows(talk.folder, CHECKS_FILE) if row["line"])
    assert problem["check"] == "ids"
    assert problem["claim_id"] == "'" + claim_id.replace("\\t", " ")
    assert problem["reason"].startswith("Problem: the topic tree has no claim ")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda each: (each.folder / INPUTS_FILE).unlink(), INPUTS_FILE),
        (lambda each: (each.folder / GRADING_FILE).unlink(), "is not graded yet"),
        (lambda each: (each.folder / GRADING_FILE).write_text("{", "utf-8"), GRADING_FILE),
        (lambda each: _shorten(each.folder / TRANSCRIPT_FILE), "turns when it was graded"),
    ],
)
def test_what_stops_the_checks_is_in_their_file(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    change: Callable[[Interview], None],
    reason: str,
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    run_gate(talk.folder)
    change(talk)
    with pytest.raises(InterviewError, match=reason):
        run_gate(talk.folder)
    left = [name for name in (SCORES_FILE, *AUDIT_FILES) if (talk.folder / name).exists()]
    assert left == [CHECKS_FILE]
    check, problem = rows(talk.folder, CHECKS_FILE)
    assert (check["check"], check["passed"], check["failed"]) == ("ready", "0", "1")
    assert problem["reason"].startswith("Problem: ") and reason in problem["reason"]


def _shorten(file: Path) -> None:
    lines = file.read_text("utf-8").splitlines(keepends=True)
    file.write_text("".join(lines[:-1]), "utf-8")


def test_the_checks_are_also_there_without_scores(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    for _ in range(2):  # the policy never does that
        ask(interview, "A-c1", "It caches it.")
    interview.finish("user")
    assert grade(Grader()) == 0
    for name in (SCORES_FILE, *AUDIT_FILES):
        (interview.folder / name).write_text("from before", "utf-8")
    assert main(["gate", str(interview.folder)]) == 1
    assert f"{CHECKS_FILE} in the same folder has the problems" in capsys.readouterr().err
    left = [name for name in (SCORES_FILE, *AUDIT_FILES) if (interview.folder / name).exists()]
    assert left == [CHECKS_FILE]
    (problem,) = (row for row in rows(interview.folder, CHECKS_FILE) if not row["passed"])
    assert problem["check"] == "policy"
    assert problem["reason"] == "Problem: the policy log has more than one move for: A-c1"
    assert events(settings, "audit.written")[-1]["files"] == [CHECKS_FILE]


def test_a_quote_is_on_one_line_short_and_named_once(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    long = "It caches\r\nthe “résumé”, " + "again " * 100
    ask(interview, "A-c1", long, '=1+1, "so"')
    interview.finish("user")
    same = graded("Met", (2, long.strip()), (4, '=1+1, "so"'))
    other = graded("Not met", (2, "It caches"))
    assert grade(Grader(same, other, same)) == 0
    run_gate(interview.folder)
    reason = claim_row(interview.folder, "A-c1")["reason"]
    assert "(the majority)" in reason
    quotes = reason.partition("answer turns 2, 4: ")[2]
    assert quotes.startswith('turn 2 "It caches the “résumé”, again again')
    assert quotes.endswith('…"; turn 4 "=1+1, "so""')
    assert quotes.count("turn 2") == 1 and len(quotes) < 260
    text = (interview.folder / CLAIMS_FILE).read_text("utf-8-sig")
    assert len(text.splitlines()) == len(rows(interview.folder, CLAIMS_FILE)) + 1


def test_a_question_that_was_not_complete_has_no_turn(
    interview: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    ask(interview, "A-c1", "It caches it.")
    interview.add_move(Move("B", "B-c1", "test"))
    say(interview, "interviewer", "Half and never said", cut=4)
    interview.finish("user")
    assert grade(Grader()) == 0
    run_gate(interview.folder)
    row = claim_row(interview.folder, "B-c1")
    assert (row["asked"], row["question_turn"], row["answer_turns"]) == ("0", "", "")
    assert "ended before" in row["reason"]


def test_a_claim_without_a_usable_grade_counts_as_not_asked(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    file = talk.folder / INPUTS_FILE
    lines = file.read_text("utf-8").splitlines()
    file.write_text("\n".join(lines[1:]), "utf-8")  # without one run of A-c1
    result = run_gate(talk.folder)
    assert result.scores and result.scores.provisional
    row = claim_row(talk.folder, "A-c1")
    assert (row["asked"], row["grade"]) == ("0", "")
    assert (row["question_turn"], row["answer_turns"]) == ("1", "2; 4")
    assert "no usable grade from every run" in row["reason"]
    check_like_a_spreadsheet(talk.folder)


def test_the_files_go_with_the_scores(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    run_gate(talk.folder)
    results = [talk.folder / name for name in (SCORES_FILE, *AUDIT_FILES)]
    assert all(file.exists() for file in results)
    (talk.folder / GRADING_FILE).unlink()
    with pytest.raises(InterviewError, match="is not graded yet"):
        run_gate(talk.folder)
    assert [file.name for file in results if file.exists()] == [CHECKS_FILE]


@pytest.mark.parametrize("name", AUDIT_FILES)
def test_a_file_that_is_open_in_a_spreadsheet_is_explained(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    run_gate(talk.folder)
    replace, unlink = Path.replace, Path.unlink

    def locked_replace(self: Path, target: Path) -> Path:
        if target.name == name:
            raise PermissionError(13, "Permission denied")
        return replace(self, target)

    def locked_unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name == name:
            raise PermissionError(13, "Permission denied")
        unlink(self, missing_ok)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", locked_replace)
        patch.setattr(Path, "unlink", locked_unlink)
        with pytest.raises(InterviewError, match=f"cannot write .*{name}.*close it there"):
            run_gate(talk.folder)
    # Only what is locked can stay, so no scores seem to belong to it.
    assert [each for each in (SCORES_FILE, *AUDIT_FILES) if (talk.folder / each).exists()] == [name]
    run_gate(talk.folder)
    check_like_a_spreadsheet(talk.folder)


def test_only_a_file_that_may_be_in_use_is_to_be_closed(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("interviewer.gate.save", full)
    with pytest.raises(InterviewError, match=f"cannot write .*{CHECKS_FILE}: No space .*device$"):
        run_gate(talk.folder)


@pytest.mark.parametrize("name", [*AUDIT_FILES, SCORES_FILE])
def test_an_interruption_leaves_no_scores_beside_newer_files(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    """``name``: the file that is about to be written when Ctrl+C comes."""
    talk.finish("user")
    assert grade(Grader()) == 0
    run_gate(talk.folder)
    file = talk.folder / INPUTS_FILE
    file.write_text(file.read_text("utf-8").replace('"Met"', '"Not met"'), "utf-8")

    def interrupted(text: str, target: Path) -> None:
        if target.name == name:
            raise KeyboardInterrupt
        save(text, target)

    with monkeypatch.context() as patch:
        patch.setattr("interviewer.gate.save", interrupted)
        with pytest.raises(KeyboardInterrupt):
            run_gate(talk.folder)
    assert not (talk.folder / SCORES_FILE).exists()
    run_gate(talk.folder)
    assert check_like_a_spreadsheet(talk.folder) == 0


def test_scores_that_cannot_be_removed_keep_their_files(
    talk: Interview,  # noqa: F811
    grade: RunGrader,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    talk.finish("user")
    assert grade(Grader()) == 0
    run_gate(talk.folder)
    results = [talk.folder / name for name in (SCORES_FILE, *AUDIT_FILES)]
    before = [file.read_bytes() for file in results]
    file = talk.folder / INPUTS_FILE
    file.write_text(file.read_text("utf-8").replace('"Met"', '"Not met"'), "utf-8")
    unlink = Path.unlink

    def locked(self: Path, missing_ok: bool = False) -> None:
        if self.name == SCORES_FILE:
            raise PermissionError(13, "Permission denied")
        unlink(self, missing_ok)

    monkeypatch.setattr(Path, "unlink", locked)
    with pytest.raises(InterviewError, match=f"cannot remove .*{SCORES_FILE}"):
        run_gate(talk.folder)
    assert [file.read_bytes() for file in results] == before
