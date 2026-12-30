"""The audit files, which make both scores checkable by hand in a spreadsheet.

``audit_claims.csv`` has a row for each claim of the topic tree and ``audit_mastery.csv`` one for
each topic (AUDIT-1). ``audit_accuracy.csv`` has one for each topic that was reached (AUDIT-2), and
``audit_checks.csv`` what the scoring gate checked (AUDIT-3). Every number has a reason that says
where it came from (AUDIT-4). The numbers are those of ``scores.json``: nothing is worked out in
another way here, only written so that it can be.
"""

import csv
import io
import re
from collections.abc import Iterable, Iterator, Sequence

from interviewer.accuracy import PRIORS
from interviewer.calibration import NOT_CALIBRATED
from interviewer.final_scores import (
    Check,
    ClaimGrade,
    FinalScores,
    Problem,
    TopicAccuracyStep,
    TopicResult,
)
from interviewer.interview_store import Interview
from interviewer.scoring_inputs import AskedClaim, ScoringInput, asked_claims
from interviewer.tree import Topic, TopicTree, level_shares

CHECKS_FILE = "audit_checks.csv"
CLAIMS_FILE = "audit_claims.csv"
MASTERY_FILE = "audit_mastery.csv"
ACCURACY_FILE = "audit_accuracy.csv"
# In the order that they are written. The checks are first: they can be there without the others.
AUDIT_FILES = (CHECKS_FILE, CLAIMS_FILE, MASTERY_FILE, ACCURACY_FILE)

CHECKS_COLUMNS = ("check", "passed", "failed", "line", "claim_id", "run", "reason")
CLAIMS_COLUMNS = (
    "claim_id",
    "topic_id",
    "asked",
    "grade",
    "question_turn",
    "answer_turns",
    "reason",
)
MASTERY_COLUMNS = (
    "topic_id",
    "level",
    "weight",
    "weight_reason",
    "pool_size",
    "asked",
    "sum_of_grades",
    "score",
    "score_reason",
)
ACCURACY_COLUMNS = (
    "topic_id",
    "weight",
    "weight_reason",
    "pool_size",
    "n_not_met",
    "n_partial",
    "n_met",
    "grades_reason",
    "prior_not_met",
    "prior_partial",
    "prior_met",
    "prior_reason",
    "delta",
    "raw_p",
    "calibrated_p",
    "certain",
    "p_reason",
)

# Each in an empty cell to the right of the table in its file, it gives the score as it is shown.
MASTERY_FORMULA = (
    "=MIN(IF(COUNTIF(H:H,1)=COUNT(H:H),100,99.99),ROUND(ROUND(100*SUMPRODUCT(C:C,H:H),8),2))"
)
ACCURACY_FORMULA = (
    "=IF(SUMPRODUCT(B:B,O:O)=0,0,MAX(0.01,MIN(IF(SUM(P:P)=COUNT(P:P),100,99.99),"
    "ROUND(ROUND(100*SUMPRODUCT(B:B,O:O)/SUM(B:B),8),2))))"
)

# A spreadsheet takes text that starts like this for a formula, whatever the quotes around it.
_FORMULA = re.compile(r"\s*[=+\-@＝＋－＠]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")

# The one check in the file if the others could not be made.
READY = "ready"

# What each check of the gate looks at, so what its numbers count.
_CHECKED = {
    READY: "The files: the interview is graded, and all that the gate needs is there and undamaged",
    "schema": "Lines of scoring_inputs.jsonl: each is a complete record",
    "end": "The interview: it is over, and it is clear which claim was left open",
    "policy": "The policy log: it asks about no claim twice",
    "weights": "The topic tree: the weights of the topics add up to the share of each level",
    "ids": "Records: the interview, the claim and its topic exist",
    "left open": "Records: none is for the claim that was left open",
    "question": "Records: the question turn is the one that asked about the claim",
    "answers": "Records: the answer turns are all that the person said about the claim",
    "quotes": "Records: each quote is word for word in one of the answer turns",
    "runs": "Claims that were asked: each has one valid record of every run of the grader",
    "grading": "The grading: it was finished",
}

QUOTE_LENGTH = 200  # characters shown; scoring_inputs.jsonl has all of them

type _Row = Sequence[str | int | float | None]


def audit_files(
    interview: Interview,
    scores: FinalScores,
    records: Iterable[ScoringInput],
    checks: Iterable[Check],
) -> dict[str, str]:
    """The text of each file, by its name.

    ``records``: those that the gate accepted, for their quotes.
    """
    return {
        CHECKS_FILE: checks_file(checks, scores.problems),
        CLAIMS_FILE: _csv(CLAIMS_COLUMNS, _claim_rows(interview, scores, records)),
        MASTERY_FILE: _csv(MASTERY_COLUMNS, _topic_rows(interview.tree, scores)),
        ACCURACY_FILE: _csv(ACCURACY_COLUMNS, _accuracy_rows(interview.tree, scores)),
    }


def _inert(cell: str | int | float | None) -> str | int | float | None:
    """Text only as text: a rejected record or a tree can have anything in it. Numbers stay."""
    if not isinstance(cell, str):
        return cell
    text = _CONTROL.sub(" ", cell)
    return f"'{text}" if _FORMULA.match(text) else text


def checks_file(checks: Iterable[Check], problems: Sequence[Problem]) -> str:
    """The text of ``audit_checks.csv``, which there also is if there are no scores."""
    return _csv(CHECKS_COLUMNS, _check_rows(checks, problems))


def _csv(columns: Sequence[str], rows: Iterable[_Row]) -> str:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows([_inert(cell) for cell in row] for row in rows)
    # Without the byte order mark, Excel does not read the file as UTF-8.
    return "\ufeff" + text.getvalue().removesuffix("\n")


def _check_rows(checks: Iterable[Check], problems: Sequence[Problem]) -> Iterator[_Row]:
    """A row for each check, and below it one for each problem that it found."""
    for check in checks:
        yield check.name, check.passed, check.failed, None, None, None, _CHECKED[check.name]
        for problem in problems:
            if problem.check == check.name:
                place = (problem.line, problem.claim_id, problem.run)
                yield check.name, None, None, *place, f"Problem: {problem.reason}"


def _claim_rows(
    interview: Interview, scores: FinalScores, records: Iterable[ScoringInput]
) -> Iterator[_Row]:
    """In the order of the tree. A claim counts as asked if the scores have a grade for it."""
    asked = {claim.move.claim_id: claim for claim in asked_claims(interview)}
    grades = {claim.claim_id: claim for claim in scores.claims}
    given: dict[str, list[ScoringInput]] = {}
    for record in records:
        given.setdefault(record.claim_id, []).append(record)
    for _, topic in interview.tree.walk():
        for claim in topic.claims:
            row = (claim.id, topic.id)
            exchange = asked.get(claim.id)
            grade = grades.get(claim.id)
            if exchange and grade:
                reason = _grade_reason(grade, exchange, given[claim.id])
                yield *row, 1, grade.value, *_turns(exchange), reason
            elif exchange:
                reason = (
                    "Counts as not asked: it was asked, but has no usable grade from every run of "
                    "the grader, so the scores are provisional"
                )
                yield *row, 0, None, *_turns(exchange), reason
            elif claim.id == scores.left_open:
                reason = "Counts as not asked: the interview ended before it could be answered"
                yield *row, 0, None, _open_question(interview), None, reason
            else:
                yield *row, 0, None, None, None, "Not asked"


def _turns(exchange: AskedClaim) -> tuple[int, str]:
    # Not with commas: a spreadsheet can take 2,4 for the number 24.
    return exchange.question.number, "; ".join(str(turn.number) for turn in exchange.answers)


def _open_question(interview: Interview) -> int | None:
    """None: the interview ended even before the question was complete."""
    turns = interview.turns[interview.moves[-1].turn - 1 :]
    return next((turn.number for turn in turns if turn.asks_first), None)


def _grade_reason(grade: ClaimGrade, exchange: AskedClaim, records: Iterable[ScoringInput]) -> str:
    worth = f"{grade.grade}, which counts {grade.value:g}"
    question = f"Question turn {exchange.question.number}"
    if not exchange.answers:
        return f"{worth}: there was no answer. {question}"
    runs = ", ".join(f"run {number} {given}" for number, given in enumerate(grade.runs, start=1))
    how = "no majority, so the middle grade" if grade.needs_review else "the majority"
    if len(set(grade.runs)) == 1:
        how = "all agree"
    # Those of the runs that gave this grade, each once.
    quotes = dict.fromkeys(
        f'turn {quote.turn} "{_shortened(quote.quote)}"'
        for record in records
        if record.grade == grade.grade
        for quote in record.evidence
    )
    answers = ", ".join(str(turn.number) for turn in exchange.answers)
    word = "turns" if len(exchange.answers) > 1 else "turn"
    return f"{worth}: {runs} ({how}). {question}, answer {word} {answers}: {'; '.join(quotes)}"


def _shortened(quote: str) -> str:
    text = " ".join(quote.split())  # on one line
    return text if len(text) <= QUOTE_LENGTH else text[:QUOTE_LENGTH].rstrip() + "…"


def _topic_rows(tree: TopicTree, scores: FinalScores) -> Iterator[_Row]:
    reasons = _weight_reasons(tree, scores)
    for topic in scores.topics:
        yield (
            topic.topic_id,
            topic.level,
            topic.points / 100,
            reasons[topic.topic_id],
            topic.pool_size,
            topic.asked,
            topic.sum_of_grades,
            topic.score,
            _score_reason(topic),
        )


def _accuracy_rows(tree: TopicTree, scores: FinalScores) -> Iterator[_Row]:
    """The settings, then each topic that was reached. The first row has no numbers of its own, so
    that a formula can take whole columns."""
    snapshot = scores.snapshot
    settings = (
        f"Method {snapshot.method}, scoring rule {snapshot.rule}, priors {snapshot.priors}, "
        f"calibration {snapshot.calibration}, delta {snapshot.delta:g} points"
    )
    yield settings, *[None] * (len(ACCURACY_COLUMNS) - 1)
    reasons = _weight_reasons(tree, scores)
    given: dict[str, list[str]] = {}
    for claim in scores.claims:
        given.setdefault(claim.topic_id, []).append(f"{claim.claim_id} {claim.grade}")
    for topic in scores.topics:
        if sure := topic.accuracy:
            grades = ", ".join(given[topic.topic_id])
            yield (
                topic.topic_id,
                topic.points / 100,
                reasons[topic.topic_id],
                topic.pool_size,
                topic.not_met,
                topic.partially_met,
                topic.met,
                f"{topic.asked} of its {topic.pool_size} claims asked: {grades}",
                *sure.prior,
                _prior_reason(snapshot.priors, topic.level),
                snapshot.delta,
                sure.raw_chance,
                sure.chance,
                int(sure.certain),
                _chance_reason(topic, sure, snapshot.delta, snapshot.calibration),
            )


def _prior_reason(priors: str, level: int) -> str:
    if level in PRIORS[priors]:
        return f"Priors {priors} for level {level}"
    return f"Priors {priors} have none for level {level}, so every grade is equally likely"


def _chance_reason(
    topic: TopicResult, sure: TopicAccuracyStep, delta: float, calibration: str
) -> str:
    if topic.asked == topic.pool_size:
        return "Certain: all its claims were asked"
    if sure.certain:
        return (
            f"Certain: whatever the grades of its {topic.pool_size - topic.asked} open claims, "
            f"its score would change by at most {delta:g} points"
        )
    chance = (
        f"{sure.raw_chance:.6g} is the chance that all {topic.pool_size} claims would score "
        f"within {delta:g} points of the {topic.asked} asked"
    )
    if calibration == NOT_CALIBRATED:
        return f"{chance}, without a calibration"
    return f"{chance}, and calibration {calibration} corrects it to {sure.chance:.6g}"


def _weight_reasons(tree: TopicTree, scores: FinalScores) -> dict[str, str]:
    """How the points of each topic follow from the level shares, as ``topic_weights`` does it."""
    shares = [f"{share:.10g}" for share in level_shares(tree)]
    total = sum(topic.importance for topic in tree.topics)
    reasons = {}
    waiting: list[tuple[int, Topic, str]] = [
        (1, topic, f" × {topic.importance:.10g}/{total:.10g} (importance of {topic.id})")
        for topic in tree.topics
    ]
    while waiting:
        level, topic, part = waiting.pop()
        own = f"{shares[level - 1]} (share of level {level})"
        if not topic.subtopics and level < len(shares):
            own = (
                f"({' + '.join(shares[level - 1 :])}) "
                f"(shares of levels {level} to {len(shares)}, as it has no subtopics)"
            )
        reasons[topic.id] = own + part
        count = len(topic.subtopics)
        waiting += [
            (level + 1, subtopic, f"{part} × 1/{count} (subtopics of {topic.id})")
            for subtopic in topic.subtopics
        ]
    return {
        topic.topic_id: f"{reasons[topic.topic_id]} = {topic.points:.6g} of 100 points"
        for topic in scores.topics
    }


def _score_reason(topic: TopicResult) -> str:
    if not topic.asked:
        return f"Not reached: none of its {topic.pool_size} claims counts as asked, so it scores 0"
    return (
        f"{topic.asked} of its {topic.pool_size} claims asked: {topic.met} Met, "
        f"{topic.partially_met} Partially met, {topic.not_met} Not met or Not answered. "
        f"{topic.sum_of_grades:g} / {topic.asked} = {topic.score:.6g}"
    )
