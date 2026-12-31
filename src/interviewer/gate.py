"""The scoring gate (GATE-S1): plain code that checks the grader's records and works out the scores.

Each record must fit the topic tree, the policy log and the transcript of its interview (GATE-S2),
its quotes must be the person's own words and no run may be missing (GATE-S3), and the weights of
the topics must add up (GATE-S4). A record that fails is never dropped silently, but kept with the
reason. The scores, see ``final_scores``, are provisional until nothing fails (GATE-S8).
"""

import logging
import math
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from pathlib import Path

from pydantic import ValidationError

from interviewer.audit import AUDIT_FILES, CHECKS_FILE, READY, audit_files, checks_file
from interviewer.final_scores import Check, FinalScores, Problem, combine_runs, final_scores
from interviewer.interview_store import Interview, InterviewError, load_info, load_interview
from interviewer.locks import when_free
from interviewer.logs import log_event
from interviewer.report import REPORT_FILE, no_scores_report, report
from interviewer.scoring_inputs import (
    AskedClaim,
    Grading,
    ScoringInput,
    asked_claims,
    load_grading,
    one_grading,
    read_inputs,
    scoring_snapshot,
    stored_leaks_problem,
)
from interviewer.summaries import save
from interviewer.transcript_page import PAGE_FILE, transcript_page
from interviewer.tree import Topic, TopicTree, TreeError, explain, level_shares, topic_weights

SCORES_FILE = "scores.json"

# If one of these fails, it is not known what the grades count for, so there are no scores at all.
_NEEDED = {"policy", "weights"}
# These are about the interview, not its grades, so no new grades mend them.
_ABOUT_THE_INTERVIEW = {"end", *_NEEDED}
# A regrade stopped, so only `interviewer grade` goes on with it: nothing is retried by itself.
_UNFINISHED = "grading"


@dataclass(frozen=True)
class Failure:
    check: str
    reason: str  # for the user, without what was said
    line: int | None = None  # of scoring_inputs.jsonl. None: it is about the interview itself
    record: ScoringInput | None = None  # None also if the line is no record
    claim_id: str | None = None  # if it is about a claim, but not about one record


@dataclass(frozen=True)
class ClaimRecords:
    """The records of a claim that was asked, without the rejected ones."""

    move: int
    claim_id: str
    records: tuple[ScoringInput, ...]
    missing: tuple[int, ...]  # the runs that have none
    surplus: tuple[int, ...]  # the runs that have more than one, or that there should not be

    @property
    def complete(self) -> bool:
        """Whether there is exactly one of each run. Only then can they be combined."""
        return not self.missing and not self.surplus


@dataclass(frozen=True)
class GateResult:
    records: tuple[ScoringInput, ...]  # those that no check of a record rejected
    checks: tuple[Check, ...]
    failures: tuple[Failure, ...]
    claims: tuple[ClaimRecords, ...] = ()  # every one that was asked, from ``check_runs``
    graded: datetime | None = None  # when the grading that was checked was finished
    inputs: bytes = b""  # scoring_inputs.jsonl as it was checked
    leaks_problem: str | None = None  # why the leaks in grading.json are not used
    scores: FinalScores | None = None  # provisional if something failed; None: cannot be made

    @property
    def only_grades_failed(self) -> bool:
        """Whether something failed that new grades can mend."""
        failed = {failure.check for failure in self.failures}
        return bool(failed) and not failed & {*_ABOUT_THE_INTERVIEW, _UNFINISHED}


class _ResultFileError(InterviewError):
    """A file of the results cannot be written or removed. The interview has no problem."""


def run_gate(folder: Path) -> GateResult:
    """Check the grades of an interview and save its scores, provisional ones if a check failed.

    The scores mark the audit files as complete: they are removed before an audit file changes, and
    saved after all of them and ``transcript.html``. ``report.md`` comes last and goes first: the
    app's page takes it as the sign that the results are complete. If there can be no scores, only
    the audit file of the checks is saved, with what is wrong, and the page and the report if the
    checks could be made.

    ``InterviewError``: there is nothing to check yet, a file that the records are checked against
    is damaged, or this version of the app cannot score the interview.

    Scores from before stay only in the last case, or if ``interview.json`` does not say with what
    they were made: this version could not make them again. In any other they would seem to be
    those of the files as they are now.
    """
    folder = folder.resolve()  # its name is the id of the interview
    scoring_snapshot(folder, load_info(folder))
    with one_grading(folder):  # so that the files and the scores are all of the same grading
        try:
            result = _run_gate(folder)
        except (InterviewError, TreeError) as error:
            try:
                _remove_results(folder)
            except InterviewError as left:
                raise InterviewError(
                    f"{error}\nA result from before is still there: {left}"
                ) from error
            if not isinstance(error, _ResultFileError):
                problem = Failure(READY, str(error))
                _save_only_checks(folder, [Check(READY, 0, 1)], [problem])
            raise
        if result.scores is None:
            _remove_results(folder)
            _save_only_checks(folder, result.checks, result.failures)
            interview = load_interview(folder)
            _save_page(interview)
            problems = [_problem(failure) for failure in result.failures]
            _save_report(folder, no_scores_report(interview, result.checks, problems))
        return result


def check_interview(folder: Path) -> tuple[Interview, Grading, GateResult]:
    """All checks of the files as they are now, without the scores. Changes nothing.

    To be called within ``one_grading``. ``InterviewError`` as in ``run_gate``.
    """
    interview = load_interview(folder)
    grading = load_grading(folder)
    if grading is None:
        raise InterviewError(f"{folder} is not graded yet: run `interviewer grade` first")
    if grading.ended is None and not grading.regraded:
        raise InterviewError(
            f"The grading of {folder} is not finished: run `interviewer grade` again for the rest"
        )
    if grading.turns != len(interview.turns):
        raise InterviewError(
            f"The transcript in {folder} had {grading.turns} turns when it was graded, and has "
            f"{len(interview.turns)} now: run `interviewer grade` again"
        )
    inputs = read_inputs(folder)
    result = check_records(interview, inputs.split(b"\n"))
    result = check_runs(interview, result, grading.runs)
    result = _check_finished(result, grading.ended is not None)
    return interview, grading, replace(result, graded=grading.ended, inputs=inputs)


def add_scores(interview: Interview, grading: Grading, result: GateResult) -> GateResult:
    """The scores for the result of ``check_interview``, or none if they cannot be made."""
    problems = [_problem(failure) for failure in result.failures]
    if any(problem.check in _NEEDED for problem in problems):
        return result
    grades = [combine_runs(claim.records) for claim in result.claims if claim.complete]
    asked = asked_claims(interview)
    leaks = grading.leaks if asked else ()  # then there is nothing to check
    # No failure: it says nothing about the grades, so the scores can be final without the leaks.
    wrong = grading.leaks_damage or stored_leaks_problem(interview, asked, leaks or ())
    if asked and wrong:
        leaks = None
        result = replace(result, leaks_problem=wrong)
    scores = final_scores(interview, grades, grading.ended, grading.stated, problems, leaks)
    return replace(result, scores=scores)


def _run_gate(folder: Path) -> GateResult:
    start = time.perf_counter()
    interview, grading, result = check_interview(folder)
    for check in result.checks:
        log_event(
            logging.WARNING if check.failed else logging.INFO,
            "gate.check",
            name=check.name,
            passed=check.passed,
            failed=check.failed,
        )
    for problem in map(_problem, result.failures):
        # Without the reason, which can have words of a damaged file.
        log_event(
            logging.WARNING,
            "gate.failed_record",
            check=problem.check,
            line=problem.line,
            claim=problem.claim_id,
            run=problem.run,
        )
    result = add_scores(interview, grading, result)
    if result.leaks_problem:
        log_event(logging.WARNING, "gate.leaks_unusable")
    scores = result.scores
    if scores is None:
        return result
    # So that an interruption leaves none beside newer audit files.
    _remove(folder / REPORT_FILE)
    _remove(folder / SCORES_FILE)
    texts = audit_files(interview, scores, result.records, result.checks)
    for name, text in texts.items():
        _save_result(text, folder / name)
    _save_page(interview)
    _save_result(scores.model_dump_json(indent=2), folder / SCORES_FILE)
    _save_report(folder, report(interview, scores, result.checks))
    log_event(logging.INFO, "audit.written", files=list(texts), topics=len(scores.topics))
    log_event(
        logging.INFO,
        "gate.scores",
        file=folder / SCORES_FILE,
        provisional=scores.provisional,
        mastery=scores.mastery,
        accuracy=scores.accuracy,
        weight_reached=scores.weight_reached,
        claims=len(scores.claims),
        needs_review=sum(claim.needs_review for claim in scores.claims),
        agreement=scores.grading_confidence.agreement,
        seconds=round(time.perf_counter() - start, 3),
    )
    if scores.leaks:
        claims = sorted({leak.claim_id for leak in scores.leaks})
        log_event(logging.WARNING, "gate.leaks", claims=claims)
    if scores.evasion.flagged:
        skipped = len(scores.evasion.not_answered)
        log_event(logging.WARNING, "gate.evasion", not_answered=skipped, claims=len(scores.claims))
    if cross_check := scores.cross_check:
        log_event(
            logging.INFO,
            "gate.cross_check_diff",
            mastery=cross_check.mastery_difference,
            accuracy=cross_check.accuracy_difference,
        )
    elif scores.claims:
        log_event(logging.WARNING, "gate.no_cross_check")
    return result


def _problem(failure: Failure) -> Problem:
    record = failure.record
    return Problem(
        check=failure.check,
        line=failure.line,
        claim_id=record.claim_id if record else failure.claim_id,
        run=record.run if record else None,
        reason=failure.reason,
    )


def _save_only_checks(folder: Path, checks: Iterable[Check], failures: Iterable[Failure]) -> None:
    problems = [_problem(failure) for failure in failures]
    _save_result(checks_file(checks, problems), folder / CHECKS_FILE)
    log_event(logging.INFO, "audit.written", files=[CHECKS_FILE], topics=0)


def _save_page(interview: Interview) -> None:
    _save_result(transcript_page(interview), interview.folder / PAGE_FILE)
    log_event(logging.INFO, "transcript.written", file=PAGE_FILE, turns=len(interview.turns))


def _save_report(folder: Path, text: str) -> None:
    _save_result(text, folder / REPORT_FILE)
    log_event(logging.INFO, "report.written", file=folder / REPORT_FILE)


def _save_result(text: str, file: Path) -> None:
    try:
        save(text, file)
    except OSError as error:
        raise _file_error("write", file, error) from error


def _remove_results(folder: Path) -> None:
    """If the scores cannot be removed, their audit files stay with them."""
    _remove(folder / REPORT_FILE)
    _remove(folder / SCORES_FILE)
    failed = None
    for name in (*AUDIT_FILES, PAGE_FILE):
        try:
            _remove(folder / name)
        except InterviewError as error:
            failed = failed or error
    if failed:
        raise failed


def _remove(file: Path) -> None:
    try:
        when_free(lambda: file.unlink(missing_ok=True))
    except OSError as error:
        raise _file_error("remove", file, error) from error


def _file_error(action: str, file: Path, error: OSError) -> _ResultFileError:
    log_event(logging.ERROR, "gate.file_failed", action=action, file=file, error=error.strerror)
    message = f"cannot {action} {file}: {error.strerror}"
    if isinstance(error, PermissionError):  # Excel locks a file that it has open
        message += ". If it is open in another program, close it there and try again"
    return _ResultFileError(message)


def check_records(interview: Interview, lines: list[bytes]) -> GateResult:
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

    for name, wrong in (
        ("end", _end_problem(interview)),
        ("policy", _policy_problem(interview)),
        ("weights", _weights_problem(interview.tree)),
    ):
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
        ("quotes", partial(_quotes_problem, interview)),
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


def check_runs(interview: Interview, result: GateResult, runs: int) -> GateResult:
    """Add the check that every claim that was asked has one valid record of each run.

    A rejected record is none, so its claim fails here too: its grades cannot be combined.
    """
    given = defaultdict(list)
    for record in result.records:
        given[record.move].append(record)
    needed = range(1, runs + 1)
    claims = []
    failures = []
    for asked in asked_claims(interview):
        records = given[asked.move.number]
        counts = Counter(record.run for record in records)
        claim = ClaimRecords(
            move=asked.move.number,
            claim_id=asked.move.claim_id,
            records=tuple(records),
            missing=tuple(run for run in needed if run not in counts),
            surplus=tuple(run for run in sorted(counts) if run not in needed or counts[run] > 1),
        )
        claims.append(claim)
        if not claim.complete:
            reason = (
                f"claim {claim.claim_id} needs one valid record of each of the runs "
                f"{_listed(needed)}; missing: {_listed(claim.missing)}; too many: "
                f"{_listed(claim.surplus)}"
            )
            failures.append(Failure("runs", reason, claim_id=claim.claim_id))
    check = Check("runs", len(claims) - len(failures), len(failures))
    return replace(
        result,
        checks=(*result.checks, check),
        failures=(*result.failures, *failures),
        claims=tuple(claims),
    )


def _check_finished(result: GateResult, finished: bool) -> GateResult:
    failures = result.failures
    if not finished:
        reason = "a regrade stopped before its end: run `interviewer grade` for the rest"
        failures = (*failures, Failure(_UNFINISHED, reason))
    check = Check(_UNFINISHED, int(finished), int(not finished))
    return replace(result, checks=(*result.checks, check), failures=failures)


def _end_problem(interview: Interview) -> str | None:
    """It must be over (GATE-S1), and the saved end and the transcript must agree on what was left
    open (GRADE-4)."""
    shown = interview.left_open
    if interview.end is None:
        return (
            "how it ended is not saved, such as after a crash. If it is over, confirm that with "
            "`interviewer end`"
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


def _weights_problem(tree: TopicTree) -> str | None:
    """Every topic has a place of its own in the tree, and all points are given out, level by level.

    A topic is written inside its parent, so it always has one. But if two have the same id, one of
    them would lose its grades to the other.
    """
    ids = Counter(id_ for _, topic in tree.walk() for id_ in _ids(topic))
    if again := [id_ for id_, count in ids.items() if count > 1]:
        return f"the topic tree has more than one place for: {', '.join(again)}"
    try:
        shares = level_shares(tree)
    except TreeError as error:
        return f"the points of the topics cannot be worked out: {error}"
    points = [0.0] * len(shares)
    for weight in topic_weights(tree):
        # A topic with no subtopics also has the points of the levels below it (SCORE-3).
        last = weight.level if weight.topic.subtopics else len(shares)
        levels = range(weight.level - 1, last)
        total = math.fsum(shares[level] for level in levels)
        for level in levels:
            points[level] += weight.points * shares[level] / total
    for level, (given, share) in enumerate(zip(points, shares, strict=True), start=1):
        if not math.isclose(given, share, abs_tol=1e-9):
            return f"the topics have {given:.10g} points of level {level}, must be {share:.10g}"
    return None


def _ids(topic: Topic) -> Iterable[str]:
    return topic.id, *(claim.id for claim in topic.claims)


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


def _quotes_problem(interview: Interview, record: ScoringInput) -> str | None:
    if record.answer_turns and not record.evidence:  # whatever the grade (GRADE-2)
        return f"it is {record.grade}, but no quote shows why"
    for number, quote in enumerate(record.evidence, start=1):
        if quote.turn not in record.answer_turns:
            return (
                f"quote {number} is from turn {quote.turn}, but the person's turns about this "
                f"claim are {_listed(record.answer_turns)}"
            )
        text = interview.turns[quote.turn - 1].said
        place = f"characters {quote.start} to {quote.end}"
        if not 0 <= quote.start < quote.end <= len(text):
            return f"quote {number}: turn {quote.turn} has no {place}"
        if text[quote.start : quote.end] != quote.quote:
            return f"quote {number} is not what turn {quote.turn} has at {place}"
        if not quote.quote.strip():
            return f"quote {number} has no words"
    return None


def _missing_turns(interview: Interview, turns: tuple[int, ...]) -> str | None:
    missing = [turn for turn in turns if not 1 <= turn <= len(interview.turns)]
    return f"the transcript has no turn {_listed(missing)}" if missing else None


def _listed(turns: Iterable[int]) -> str:
    return ", ".join(map(str, turns)) or "none"
