"""The scoring gate (GATE-S1): plain code that checks the grader's records, without Claude.

So far it checks their structure (GATE-S2): each record must fit the topic tree, the policy log and
the transcript of its interview. A record that does not is never dropped silently, but kept with
the reason.
"""

import logging
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from pydantic import ValidationError

from interviewer.interview_store import Interview, InterviewError, load_interview
from interviewer.logs import log_event
from interviewer.scoring_inputs import (
    AskedClaim,
    ScoringInput,
    asked_claims,
    load_grading,
    read_lines,
)
from interviewer.tree import explain


@dataclass(frozen=True)
class Failure:
    check: str
    reason: str  # for the user, without what was said
    line: int | None = None  # of scoring_inputs.jsonl. None: it is about the interview itself
    record: ScoringInput | None = None  # None also if the line is no record


@dataclass(frozen=True)
class Check:
    name: str
    passed: int
    failed: int


@dataclass(frozen=True)
class GateResult:
    records: tuple[ScoringInput, ...]  # those that passed every check
    checks: tuple[Check, ...]
    failures: tuple[Failure, ...]


def run_gate(folder: Path) -> GateResult:
    """Check the grades of an interview. ``InterviewError``: there is nothing to check yet, or a
    file that the records are checked against is damaged."""
    folder = folder.resolve()  # its name is the id of the interview
    interview = load_interview(folder)
    grading = load_grading(folder)
    if grading is None:
        raise InterviewError(f"{folder} is not graded yet: run `interviewer grade` first")
    if grading.ended is None:
        raise InterviewError(
            f"The grading of {folder} is not finished: run `interviewer grade` again for the rest"
        )
    if grading.turns != len(interview.turns):
        raise InterviewError(
            f"The transcript in {folder} had {grading.turns} turns when it was graded, and has "
            f"{len(interview.turns)} now: run `interviewer grade` again"
        )
    result = check_structure(interview, read_lines(folder))
    for check in result.checks:
        log_event(
            logging.WARNING if check.failed else logging.INFO,
            "gate.check",
            name=check.name,
            passed=check.passed,
            failed=check.failed,
        )
    return result


def check_structure(interview: Interview, lines: list[bytes]) -> GateResult:
    """``lines``: those of scoring_inputs.jsonl.

    A record that fails a check does not get to the next one, which could not make sense of it.
    """
    failures = []
    records = []  # with the number of their line
    for number, line in enumerate(lines, start=1):
        if line.strip():
            try:
                records.append((number, ScoringInput.model_validate_json(line)))
            except ValidationError as error:
                failures.append(Failure("schema", f"it is damaged:{explain(error)}", number))
    checks = [Check("schema", len(records), len(failures))]

    for name, wrong in (("end", _end_problem(interview)), ("policy", _policy_problem(interview))):
        if wrong:
            failures.append(Failure(name, wrong))
        checks.append(Check(name, int(not wrong), int(bool(wrong))))

    asked = {claim.move.number: claim for claim in asked_claims(interview)}
    topics = {claim.id: topic.id for _, topic in interview.tree.walk() for claim in topic.claims}
    steps: list[tuple[str, Callable[[ScoringInput], str | None]]] = [
        ("ids", partial(_id_problem, interview.folder.name, topics)),
        ("left open", partial(_left_open_problem, interview)),
        ("question", partial(_question_problem, interview, asked)),
        ("answers", partial(_answers_problem, interview, asked)),
    ]
    for name, problem in steps:
        passed = []
        for number, record in records:
            if reason := problem(record):
                failures.append(Failure(name, reason, number, record))
            else:
                passed.append((number, record))
        checks.append(Check(name, len(passed), len(records) - len(passed)))
        records = passed
    return GateResult(tuple(record for _, record in records), tuple(checks), tuple(failures))


def _end_problem(interview: Interview) -> str | None:
    """It must be over (GATE-S1), and the saved end and the transcript must agree on what was left
    open (GRADE-4)."""
    shown = interview.left_open
    if interview.end is None:
        return (
            "how it ended is not saved, such as after a crash, so nothing confirms that it is over"
        )
    saved = interview.end.left_open
    if saved == shown:
        return None
    return (
        f"the claim left open is {saved or 'none'} by the saved end of the interview, but "
        f"{shown or 'none'} by the transcript"
    )


def _policy_problem(interview: Interview) -> str | None:
    """The policy never asks about a claim again, so each has one grade in each run (GRADE-4)."""
    counts = Counter(move.claim_id for move in interview.moves)
    if again := [claim_id for claim_id, count in counts.items() if count > 1]:
        return f"the policy log has more than one move for: {', '.join(again)}"
    return None


def _id_problem(interview: str, topics: dict[str, str], record: ScoringInput) -> str | None:
    if record.interview != interview:
        return f"it is of the interview {record.interview}, but this folder is {interview}"
    if record.claim_id not in topics:
        return f"the topic tree has no claim {record.claim_id}"
    if record.topic_id not in topics.values():
        return f"the topic tree has no topic {record.topic_id}"
    if record.topic_id != topics[record.claim_id]:
        topic = topics[record.claim_id]
        return f"claim {record.claim_id} is of topic {topic}, not {record.topic_id}"
    return None


def _left_open_problem(interview: Interview, record: ScoringInput) -> str | None:
    if interview.left_open and record.move == interview.moves[-1].number:
        return f"claim {interview.left_open} was left open, so it counts as not asked"
    return None


def _question_problem(
    interview: Interview, asked: dict[int, AskedClaim], record: ScoringInput
) -> str | None:
    if not 1 <= record.move <= len(interview.moves):
        return f"the policy log has no move {record.move}"
    move = interview.moves[record.move - 1]
    if (move.claim_id, move.topic_id) != (record.claim_id, record.topic_id):
        return (
            f"move {move.number} asked about claim {move.claim_id} of topic {move.topic_id}, not "
            f"about claim {record.claim_id} of topic {record.topic_id}"
        )
    if missing := _missing_turns(interview, (record.question_turn,)):
        return missing
    question = asked[record.move].question.number
    if record.question_turn != question:
        return f"the question of move {record.move} is turn {question}, not {record.question_turn}"
    return None


def _answers_problem(
    interview: Interview, asked: dict[int, AskedClaim], record: ScoringInput
) -> str | None:
    if missing := _missing_turns(interview, record.answer_turns):
        return missing
    answers = tuple(turn.number for turn in asked[record.move].answers)
    if record.answer_turns != answers:
        return (
            f"the person's turns about this claim are {_listed(answers)}, but the record has "
            f"{_listed(record.answer_turns)}"
        )
    if answers:
        return None
    if record.grade != "Not answered":
        return f"the person said nothing about this claim, so it cannot be {record.grade}"
    if record.evidence:
        return "the person said nothing about this claim, so there can be no quote"
    return None


def _missing_turns(interview: Interview, turns: tuple[int, ...]) -> str | None:
    missing = [turn for turn in turns if not 1 <= turn <= len(interview.turns)]
    return f"the transcript has no turn {_listed(missing)}" if missing else None


def _listed(turns: Iterable[int]) -> str:
    return ", ".join(map(str, turns)) or "none"
