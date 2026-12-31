"""``report.md`` (STORE-4): the results of an interview, to read.

It shows the numbers of ``scores.json`` and works out none itself. The app's page shows this same
file, and knows only the Markdown that is used here: see ``web/results.ts``.
"""

import re
from collections.abc import Iterable, Iterator, Sequence

from interviewer.accuracy import reported_chance
from interviewer.audit import (
    ACCURACY_FILE,
    ACCURACY_FORMULA,
    CHECKS_FILE,
    CLAIMS_FILE,
    MASTERY_FILE,
    MASTERY_FORMULA,
)
from interviewer.final_scores import Check, FinalScores, Problem, TopicResult
from interviewer.interview_store import Interview
from interviewer.scoring_inputs import GRADING_FILE
from interviewer.transcript_page import PAGE_FILE

REPORT_FILE = "report.md"

# In the report if there are no scores, and in no other: text from elsewhere has its * escaped.
NO_SCORES = "**There are no scores**"

_SPECIAL = re.compile(r"([\\`*_\[\]<>|#~&])")


def report(interview: Interview, scores: FinalScores, checks: Iterable[Check]) -> str:
    return _joined(
        _top(interview),
        _provisional(scores),
        _scores(scores),
        _to_look_at(scores),
        _topics(interview, scores),
        _checks(checks, scores.problems),
        _spreadsheet(),
    )


def no_scores_report(
    interview: Interview, checks: Iterable[Check], problems: Sequence[Problem]
) -> str:
    """If something is wrong with the interview itself, so that there can be no scores."""
    why = f"{NO_SCORES}, because of the problems below."
    return _joined(_top(interview), [why], _checks(checks, problems))


def _joined(*parts: Iterable[str]) -> str:
    return "\n\n".join(block for part in parts for block in part)


def _text(text: str) -> str:
    """Only as text, on one line: it can come from the content, from Claude or a damaged file."""
    return _SPECIAL.sub(r"\\\1", " ".join(text.split()))


def _table(*rows: Sequence[str]) -> str:
    """The first row is the heading. The cells are Markdown already."""
    head, *rest = rows
    return "\n".join(f"| {' | '.join(row)} |" for row in (head, ["---"] * len(head), *rest))


def _list(items: Iterable[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def _turn(number: int) -> str:
    return f"[turn {number}]({PAGE_FILE}#turn-{number})"


def _top(interview: Interview) -> Iterator[str]:
    info = interview.info
    yield f"# Results: {_text(info.content)}"
    yield (
        f"Interview of {info.created.astimezone():%Y-%m-%d %H:%M}. "
        f"All that was said: [{_text(PAGE_FILE)}]({PAGE_FILE})"
    )
    end = interview.end
    if end and end.incomplete:
        yield (
            "**The transcript is incomplete:** the last thing said could not be saved. An answer "
            "that is missing is not graded, so the scores can be wrong."
        )
    elif end and end.reason == "crash":
        yield (
            "**The transcript can be incomplete:** the app stopped during the interview, so the "
            "last thing said may be missing."
        )


def _provisional(scores: FinalScores) -> Iterator[str]:
    if scores.provisional:
        yield (
            "**These scores are PROVISIONAL**, because of the problems under Checks. A claim "
            "without a usable grade is left out, so the scores can still change."
        )


def _scores(scores: FinalScores) -> Iterator[str]:
    yield "## Scores"
    head = ["", "Score"]
    mastery = ["**Mastery Score**", f"**{scores.mastery:.2f}**"]
    accuracy = ["**Accuracy Score**", f"**{scores.accuracy:.2f}**"]
    if stated := scores.cross_check:
        head += ["Claude's own calculation", "Difference"]
        mastery += [f"{stated.mastery:.2f}", f"{stated.mastery_difference:+.2f}"]
        accuracy += [f"{stated.accuracy:.2f}", f"{stated.accuracy_difference:+.2f}"]
    yield _table(head, mastery, accuracy)
    if stated:
        yield "The first number is the result. Claude's own calculation is only there to compare."
    elif scores.claims:
        yield "There are no scores of Claude to compare with."
    reached = sum(topic.accuracy is not None for topic in scores.topics)
    yield _list(
        [
            "Mastery is how much of the content you showed that you know, from 0 to 100. A topic "
            "that was not reached counts 0.",
            "Accuracy is how sure it is, from 0 to 100, that the claims asked stand for the whole "
            "of each topic that was reached.",
            f"Weight reached: {scores.weight_reached:.2f} of 100 points, in {reached} of "
            f"{len(scores.topics)} topics. It is the highest Mastery Score that these topics could "
            "give.",
            _grading_confidence(scores),
        ]
    )


def _grading_confidence(scores: FinalScores) -> str:
    sure = scores.grading_confidence
    if sure.agreement is None:
        return "Grading confidence: not known, because no claim was graded more than once."
    unsure = sum(claim.needs_review for claim in scores.claims)
    return (
        f"Grading confidence: {100 * sure.agreement:.2f}% agreement between the runs of the "
        f"grader, and no majority for {unsure} of {sure.claims} claims. The Accuracy Score takes "
        "the grades as right."
    )


def _to_look_at(scores: FinalScores) -> Iterator[str]:
    """What makes the interview less reliable. It changes no score."""
    items = []
    if scores.evasion.flagged:
        skipped = scores.evasion.not_answered
        items.append(
            f"**Often not answered:** {len(skipped)} of {len(scores.claims)} claims, "
            f"{_text(', '.join(skipped))}. Each counts as wrong."
        )
    for leak in scores.leaks or ():
        items.append(
            f"**Given away:** claim {_text(leak.claim_id)}, by the interviewer in "
            f"{_turn(leak.turn)}. `{GRADING_FILE}` has the words."
        )
    if scores.leaks is None:
        items.append("**Not checked:** whether the interviewer gave answers away.")
    for claim in scores.claims:
        if claim.needs_review:
            items.append(
                f"**No majority:** claim {_text(claim.claim_id)} was graded "
                f"{', '.join(claim.runs)}. It counts as {claim.grade}, the middle one."
            )
    if items:
        yield "## Please look at these yourself"
        yield "They make the interview less reliable. The scores are not changed because of them."
        yield _list(items)


def _topics(interview: Interview, scores: FinalScores) -> Iterator[str]:
    titles = {topic.id: topic.title for _, topic in interview.tree.walk()}
    yield "## Topics"
    yield _table(
        ["Topic", "Points", "Claims asked", "Score", "Confidence"],
        *(_topic(topic, titles[topic.topic_id]) for topic in scores.topics),
    )
    yield (
        "Points is what the topic counts, of 100 in all. Confidence is the chance, in percent, "
        f"that its score would change by at most {scores.snapshot.delta:g} points if all its "
        "claims were asked."
    )
    if scores.left_open:
        yield (
            f"Claim {_text(scores.left_open)} counts as not asked, because the interview ended "
            "before you could answer it."
        )


def _topic(topic: TopicResult, title: str) -> list[str]:
    asked, sure = "not reached", "-"
    if step := topic.accuracy:
        asked = f"{topic.asked} of {topic.pool_size}"
        sure = f"{reported_chance(100 * step.chance, step.certain):.2f}"
    name = f"{_text(topic.topic_id)} {_text(title)}"
    return [name, f"{topic.points:.2f}", asked, f"{100 * topic.score:.2f}", sure]


def _checks(checks: Iterable[Check], problems: Sequence[Problem]) -> Iterator[str]:
    yield "## Checks"
    yield f"What the app checked before it worked out the scores. `{CHECKS_FILE}` says more."
    yield _table(
        ["Check", "Passed", "Failed"],
        *([check.name, str(check.passed), str(check.failed)] for check in checks),
    )
    if problems:
        yield f"Problems: {len(problems)}"
        yield _list(map(_problem, problems))
    else:
        yield "No problems were found."


def _problem(problem: Problem) -> str:
    place = [f"**{problem.check}**"]
    if problem.line is not None:
        place.append(f"line {problem.line}")
    if problem.claim_id is not None:
        place.append(f"claim {_text(problem.claim_id)}")
    if problem.run is not None:
        place.append(f"run {problem.run}")
    return f"{', '.join(place)}: {_text(problem.reason)}"


def _spreadsheet() -> Iterator[str]:
    yield "## Check the scores in a spreadsheet"
    for name, file, formula in (
        ("Mastery", MASTERY_FILE, MASTERY_FORMULA),
        ("Accuracy", ACCURACY_FILE, ACCURACY_FORMULA),
    ):
        yield (
            f"Open `{file}`, in the same folder as this report. In an empty cell to the right of "
            f"the table, this formula gives the {name} Score:"
        )
        yield f"```\n{formula}\n```"
    yield f"`{CLAIMS_FILE}` has the grade of each claim, and why it got that grade."
