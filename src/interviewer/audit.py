"""The audit files, which make the Mastery Score checkable by hand in a spreadsheet (AUDIT-1).

``audit_claims.csv`` has a row for each claim of the topic tree and ``audit_mastery.csv`` one for
each topic. Every number has a reason that says where it came from (AUDIT-4). The numbers are those
of ``scores.json``: nothing is worked out in another way here, only written so that it can be.
"""

import csv
import io
from collections.abc import Iterable, Iterator, Sequence

from interviewer.final_scores import ClaimGrade, FinalScores, TopicResult
from interviewer.interview_store import Interview
from interviewer.scoring_inputs import AskedClaim, ScoringInput, asked_claims
from interviewer.tree import Topic, TopicTree, level_shares

CLAIMS_FILE = "audit_claims.csv"
MASTERY_FILE = "audit_mastery.csv"
AUDIT_FILES = (CLAIMS_FILE, MASTERY_FILE)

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

QUOTE_LENGTH = 200  # characters shown; scoring_inputs.jsonl has all of them

type _Row = Sequence[str | int | float | None]


def audit_files(
    interview: Interview, scores: FinalScores, records: Iterable[ScoringInput]
) -> dict[str, str]:
    """The text of each file, by its name.

    ``records``: those that the gate accepted, for their quotes.
    """
    return {
        CLAIMS_FILE: _csv(CLAIMS_COLUMNS, _claim_rows(interview, scores, records)),
        MASTERY_FILE: _csv(MASTERY_COLUMNS, _topic_rows(interview.tree, scores)),
    }


def _csv(columns: Sequence[str], rows: Iterable[_Row]) -> str:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    # Without the byte order mark, Excel does not read the file as UTF-8.
    return "\ufeff" + text.getvalue().removesuffix("\n")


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
    reasons = _weight_reasons(tree)
    for topic in scores.topics:
        yield (
            topic.topic_id,
            topic.level,
            topic.points / 100,
            f"{reasons[topic.topic_id]} = {topic.points:.6g} of 100 points",
            topic.pool_size,
            topic.asked,
            topic.sum_of_grades,
            topic.score,
            _score_reason(topic),
        )


def _weight_reasons(tree: TopicTree) -> dict[str, str]:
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
    return reasons


def _score_reason(topic: TopicResult) -> str:
    if not topic.asked:
        return f"Not reached: none of its {topic.pool_size} claims counts as asked, so it scores 0"
    return (
        f"{topic.asked} of its {topic.pool_size} claims asked: {topic.met} Met, "
        f"{topic.partially_met} Partially met, {topic.not_met} Not met or Not answered. "
        f"{topic.sum_of_grades:g} / {topic.asked} = {topic.score:.6g}"
    )
