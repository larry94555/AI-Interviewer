"""The HTML report of ``interviewer harness run`` (EVAL-6): one file that needs nothing else."""

from collections.abc import Sequence
from html import escape
from itertools import groupby
from pathlib import Path

from interviewer.accuracy import ScoringSnapshot
from interviewer.metrics import (
    ALL_PROFILES,
    MAX_BAND_GAP,
    MAX_BIAS,
    MAX_ERROR,
    MIN_BAND_TOPICS,
    T2_QUESTIONS,
    Band,
    Metrics,
    average_gap,
)
from interviewer.policy import TARGET_ACCURACY
from interviewer.simulate import PROFILES
from interviewer.summaries import save

_STYLE = """
:root { color-scheme: light dark; --page: #f9f9f9; --card: #ffffff; --ink: #191919;
  --soft: #666666; --grid: #e7e7e7; --data: #257de0; }
@media (prefers-color-scheme: dark) { :root { --page: #0b0b0b; --card: #191919; --ink: #efefef;
  --soft: #9c9c9c; --grid: #303030; --data: #338ced; } }
body { background: var(--page); color: var(--ink); font: 15px/1.5 system-ui, sans-serif;
  max-width: 1400px; margin: 2rem auto; padding: 0 1rem; }
section { background: var(--card); border-radius: 8px; padding: 1rem 1.5rem; margin: 1.5rem 0; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; font-variant-numeric: tabular-nums; }
th, td { padding: .3rem .5rem; text-align: right; border-bottom: 1px solid var(--grid); }
td { white-space: nowrap; }
th { color: var(--soft); font-weight: 500; }
th:first-child, td:first-child { text-align: left; padding-left: 0; }
td.miss { font-weight: 700; }
.plots { display: flex; flex-wrap: wrap; gap: 1rem 1.5rem; }
figure { margin: 0; }
figcaption { font-weight: 600; }
.note { color: var(--soft); }
svg { display: block; max-width: 100%; }
svg text { fill: var(--soft); font: 11px system-ui, sans-serif; }
.grid { stroke: var(--grid); }
.allowed { fill: var(--grid); opacity: .6; }
.data { fill: var(--data); stroke: var(--card); stroke-width: 2; }
.few { fill: var(--card); stroke: var(--data); stroke-width: 2; }
"""


# Around the part about Tier 1, which has its own command, so that each command can write its part
# and keep the other's.
_TIER1_START, _TIER1_END = "<!-- Tier 1 -->\n", "<!-- End of Tier 1 -->\n"


def write_report(
    file: Path,
    groups: Sequence[Metrics],
    runs: int,
    questions: int,
    seed: int,
    snapshot: ScoringSnapshot,
    results_sha256: str,
) -> None:
    """Write a report about these groups, which are in the order of their policies."""
    if groups:
        body = _guide(questions) + "".join(
            _policy_section(policy, list(profiles), questions in T2_QUESTIONS)
            for policy, profiles in groupby(groups, key=lambda group: group.policy)
        )
    else:
        body = "<p>Nothing to report: no interview was held out. It takes at least 8 runs.</p>"
    page = _page(
        f"<p>{runs} simulated interviews of up to {questions} questions for each policy and "
        f"kind of candidate, seed {seed}, scored with priors {snapshot.priors} "
        f"and calibration {snapshot.calibration}. Only the held out ones are measured here.</p>\n"
        f'<p class="note">SHA-256 of the results.jsonl it is about: {results_sha256}</p>\n'
        f"{body}"
    )
    file.write_text(page, encoding="utf-8")


def _page(body: str) -> str:
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>Harness report</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n"
        f"<h1>Harness report</h1>\n{body}</body>\n</html>\n"
    )


def tier1_part(report_file: Path) -> str:
    """What a report has about Tier 1. Empty if there is none."""
    _, start, rest = _read(report_file).partition(_TIER1_START)
    part, end, _ = rest.partition(_TIER1_END)
    return start + part + end if end else ""


def keep_tier1(old_report: Path, new_report: Path) -> None:
    """Put what the old one has about Tier 1 in the new one. To be called in the lock that a change
    of the old one needs too, else it could be lost."""
    if part := tier1_part(old_report):
        new_report.write_text(_with_tier1(_read(new_report), part), "utf-8")


def write_tier1(
    report_file: Path,
    verified: Sequence[Metrics],
    others: Sequence[Metrics],
    questions: int,
    content: str,
    setup: str,
) -> None:
    """Put these groups in the report, in place of what it had about Tier 1. The rest stays.

    ``others``: of interviews with something that the check did not pass. They are not judged.
    ``setup``: what all of them were made with.
    """
    judged = "<p>None yet.</p>"
    if verified:
        # T-3 is about all profiles together, so the bands of only some of them settle nothing.
        every = {group.profile for group in verified} >= set(PROFILES)
        table = _summary_table(verified, questions in T2_QUESTIONS, judge_t3=every)
        judged = f'<div class="scroll">{table}</div>'
        if not every:
            judged += '<p class="note">T-3 is judged once every kind of candidate is covered.</p>'
    part = f"""{_TIER1_START}<section>
<h2>Tier 1: interviews with Claude as the candidate</h2>
<p>Interviews of up to {questions} questions about {escape(content)}, with the real interviewer,
grader and scoring gate. Claude answers as a candidate of each kind would, whose knowledge is known.
The columns are those of the simulated interviews. M* takes the claims that were not asked from the
Tier 1 reference, with one grade of the real grader for each.</p>
<p class="note">All with {escape(setup)}.</p>
<h3>Fully checked</h3>
<p class="note">With few interviews of a kind, its bias and error are mostly luck: the marks for T-2
are then only a first look.</p>
{judged}
"""
    if others:
        table = _summary_table(others, judge_t2=False, judge_t3=False)
        part += f"""<h3>Not fully checked, so not judged</h3>
<p class="note">In each of these an answer did not read as this candidate should answer, a question
was not fair, or a right grade stands in for one that the grader could not give. They are only an
indication, and no evidence for a target.</p>
<div class="scroll">{table}</div>
"""
    part += f"</section>\n{_TIER1_END}"
    page = _read(report_file) or _page(
        "<p>No simulated interviews yet: <code>interviewer harness run</code>.</p>\n"
    )
    page = page.replace(tier1_part(report_file) or _TIER1_START, "")
    save(_with_tier1(page, part).rstrip("\n"), report_file)


def _with_tier1(page: str, part: str) -> str:
    body, end, rest = page.rpartition("</body>")
    return f"{body}{part}{end}{rest}"


def _read(report_file: Path) -> str:
    """Empty if there is none."""
    try:
        return report_file.read_text("utf-8")
    except FileNotFoundError:
        return ""


def _guide(questions: int) -> str:
    in_scope = questions in T2_QUESTIONS
    scope = "" if in_scope else f" <b>Not evaluated here: these have {questions}.</b>"
    return f"""<section>
<h2>What is measured</h2>
<ul>
<li><b>Bias</b> and <b>error</b>: how far the Mastery Score is from M*, the score if every claim of
the topics that were reached had been asked. A question that got no usable answer counts as wrong in
both. Bias is the average difference (above 0 means the score is
too high), error the average distance. Target T-2, for interviews of about 30 minutes (25 to 40
questions): a bias of at most {MAX_BIAS} points either way and an error of at most {MAX_ERROR},
for each kind of candidate by itself.{scope} <b>Bias if all answered</b> compares the score with
what it would be if the candidate had answered all those claims. Skipping a question lowers the
score by design, and this shows by how much. It has no target.</li>
<li><b>Questions to {TARGET_ACCURACY}</b>: the median number of questions until the Accuracy Score
first was {TARGET_ACCURACY}, or a dash if it never was in most interviews. <b>Reached
{TARGET_ACCURACY}</b> is the share of interviews in which it was.</li>
<li><b>Confidence</b>: the app states, for each topic it reached, the chance that the topic's score
is close to its score if all its claims were asked. Topics are put in bands by that chance. Of the
topics given about 70%, about 70% should turn out close. Target T-3: within {MAX_BAND_GAP} points in
every band. A band with fewer than {MIN_BAND_TOPICS} topics is not judged, because luck alone could
make it miss; more <code>--runs</code> fill it. The result is open as long as such a band is left
and no other one misses. <b>Average gap</b> is how far the chance stated for a topic is from how
often its band was right, over all topics. The <b>uniform prior</b> and <b>not calibrated</b>
columns are about the same topics, with the chances stated before the priors were fitted and before
the calibration, so they show what each of the two changed. Topics that were certain, because no
open claim could move them, are left out. A calibration is fitted on the interviews of one policy,
<code>adaptive</code>, which real interviews use, and can make the chances of another policy
worse.</li>
<li><b>Estimated questions</b>: after 0, 10 and 20 questions, the app estimates how many the
interview needs in all until the Accuracy Score is next {TARGET_ACCURACY}. It plays the rest many
times, with answers drawn from what it knows by then. <b>Needed</b> is how many it really took:
these interviews went on past their usual end to find out. No target is set for it yet.</li>
</ul>
</section>
"""


def _policy_section(policy: str, groups: Sequence[Metrics], judge_t2: bool) -> str:
    plots = "".join(
        f"<figure><figcaption>{group.profile}</figcaption>{_reliability_plot(group)}</figure>\n"
        for group in groups
    )
    return f"""<section>
<h2>Policy: {policy}</h2>
<div class="scroll">{_summary_table(groups, judge_t2)}</div>
{_estimate_part(groups)}<h3>Confidence in each topic</h3>
<p class="note">Across: the chance the app stated. Up: how often it was right. A dot is one band:
inside the gray strip it meets the target, and a hollow one has too few topics to judge.</p>
<div class="plots">
{plots}</div>
<details><summary>The numbers behind these plots</summary>
<div class="scroll">{_band_table(groups)}</div></details>
</section>
"""


def _estimate_part(groups: Sequence[Metrics]) -> str:
    rows = [
        [
            _cell(group.profile),
            _cell(made.asked),
            _cell(made.interviews),
            _cell(_questions(made.needed)),
            _cell(_questions(made.estimated)),
            _cell("–" if made.error is None else made.error),
            _cell(f"{made.in_range:.0f}%"),
        ]
        for group in groups
        for made in group.estimates
    ]
    if not rows:
        return ""
    headings = (
        "Candidate",
        "Estimated after",
        "Interviews",
        "Needed",
        "Estimated",
        "Off by",
        "Within the range",
    )
    return f"""<h3>Estimated questions to {TARGET_ACCURACY}</h3>
<p class="note">Medians, over the interviews that were below {TARGET_ACCURACY} at that point, also
those that had been there before: a new topic can lower the score again. Under Needed, "never" means
that the policy ran out of questions first. Under Estimated, it is a forecast: at least half of the
plays ran out, though others may have got there. A dash means that in most interviews only one of
the two was never. Each estimate comes with a range meant to
hold 8 times in 10.</p>
<div class="scroll">{_table(headings, rows)}</div>
"""


def _questions(number: int | None) -> str:
    return "never" if number is None else str(number)


def _table(headings: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    head = "".join(f"<th>{heading}</th>" for heading in headings)
    body = "".join(f"<tr>{''.join(cells)}</tr>\n" for cells in rows)
    return f"<table>\n<thead><tr>{head}</tr></thead>\n<tbody>\n{body}</tbody></table>"


def _cell(text: object) -> str:
    return f"<td>{text}</td>"


def _verdict(text: str, meets_target: bool | None) -> str:
    if meets_target is None:
        return _cell(f"{text}, open")
    return _cell(f"{text} ✓") if meets_target else f'<td class="miss">{text} ✗ misses</td>'


def _summary_table(groups: Sequence[Metrics], judge_t2: bool, judge_t3: bool = True) -> str:
    rows = []
    for group in groups:
        reached = 100 * group.reached_target / group.interviews
        median = group.questions_to_target
        bias, error = f"{group.bias:+.2f}", f"{group.error:.2f}"
        # All profiles together can look good while one of them misses: only describe those.
        judged_alone = judge_t2 and group.profile != ALL_PROFILES
        rows.append(
            [
                _cell(group.profile),
                _cell(group.interviews),
                _verdict(bias, group.bias_meets_target) if judged_alone else _cell(bias),
                _verdict(error, group.error_meets_target) if judged_alone else _cell(error),
                _cell(f"{group.answered_bias:+.2f}"),
                _cell("–" if median is None else median),
                _cell(f"{reached:.0f}%"),
                _cell(_on_target(group.uncalibrated_bands)),
                _verdict(_on_target(group.bands), group.bands_meet_target)
                if judge_t3
                else _cell("–"),
                _cell(len(group.bands) - len(group.judged_bands)),
                _cell(_gap(group.uniform_bands)),
                _cell(_gap(group.uncalibrated_bands)),
                _cell(_gap(group.bands)),
                _cell(group.certain_topics),
            ]
        )
    headings = (
        "Candidate",
        "Interviews",
        "Bias (T-2)",
        "Error (T-2)",
        "Bias if all answered",
        f"Questions to {TARGET_ACCURACY}",
        f"Reached {TARGET_ACCURACY}",
        "Judged bands on target, not calibrated",
        "Judged bands on target (T-3)",
        "Bands not judged",
        "Average gap, uniform prior",
        "Average gap, not calibrated",
        "Average gap",
        "Certain topics",
    )
    return _table(headings, rows)


def _on_target(bands: Sequence[Band]) -> str:
    judged = [band for band in bands if band.judged]
    return f"{sum(band.meets_target for band in judged)} of {len(judged)}"


def _gap(bands: Sequence[Band]) -> str:
    gap = average_gap(bands)
    return "–" if gap is None else f"{gap:.1f}"


def _band_table(groups: Sequence[Metrics]) -> str:
    rows = [
        [
            _cell(group.profile),
            _cell(f"{band.stated:.1f}%"),
            _cell(f"{band.observed:.1f}%"),
            _cell(band.topics),
            _verdict(f"{band.observed - band.stated:+.1f}", band.meets_target)
            if band.judged
            else _cell("too few topics"),
        ]
        for group in groups
        for band in group.bands
    ]
    return _table(("Candidate", "Stated", "Right", "Topics", "Difference (T-3)"), rows)


def _reliability_plot(group: Metrics) -> str:
    """Stated against observed, with the strip that meets the target around the diagonal."""
    left, top, side, gap = 40, 8, 180, MAX_BAND_GAP

    def at(stated: float, observed: float) -> str:
        return f"{left + side * stated / 100:.1f},{top + side * (1 - observed / 100):.1f}"

    strip = ((0, 0), (0, gap), (100 - gap, 100), (100, 100), (100, 100 - gap), (gap, 0))
    parts = [f'<polygon class="allowed" points="{" ".join(at(*corner) for corner in strip)}"/>']
    for tick in (0, 50, 100):
        x, y = at(tick, tick).split(",")
        parts.append(
            f'<line class="grid" x1="{left}" x2="{left + side}" y1="{y}" y2="{y}"/>'
            f'<line class="grid" x1="{x}" x2="{x}" y1="{top}" y2="{top + side}"/>'
            f'<text x="{x}" y="{top + side + 16}" text-anchor="middle">{tick}%</text>'
            f'<text x="{left - 6}" y="{float(y) + 4}" text-anchor="end">{tick}%</text>'
        )
    for band in group.bands:
        x, y = at(band.stated, band.observed).split(",")
        parts.append(
            f'<circle class="{"data" if band.judged else "few"}" cx="{x}" cy="{y}" r="5">'
            f"<title>Stated {band.stated:.1f}%, right {band.observed:.1f}%, "
            f"{band.topics} topics</title></circle>"
        )
    return f'<svg width="236" viewBox="0 0 236 212" role="img">{"".join(parts)}</svg>'
