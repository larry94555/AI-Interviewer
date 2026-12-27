import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from interviewer.accuracy import DEFAULT_SNAPSHOT
from interviewer.cli import main
from interviewer.harness_report import write_report
from interviewer.metrics import ALL_PROFILES, Band, EstimateMetrics, Metrics
from interviewer.policy import POLICIES
from interviewer.simulate import PROFILES

GOOD = Band(topics=200, stated=75, observed=70)
BAD = Band(topics=200, stated=45, observed=80)
FEW = Band(topics=5, stated=15, observed=100)


def _group(
    bands: tuple[Band, ...],
    bias: float = 1,
    error: float = 2,
    median: int | None = 21,
    profile: str = "random",
    estimates: tuple[EstimateMetrics, ...] = (),
) -> Metrics:
    other_bands = ((GOOD, GOOD), (BAD,))
    return Metrics(
        "adaptive", profile, 40, bias, error, -9, 30, median, bands, 7, *other_bands, estimates
    )


class _Tables(HTMLParser):
    """The text of every table cell, and a check that all tags are closed in order."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.cells: list[str] = []
        self._open: list[str] = []
        self.feed(page)
        assert self._open == []

    def handle_starttag(self, tag: str, attrs: object) -> None:
        if tag != "meta":
            self._open.append(tag)
        if tag == "td":
            self.cells.append("")

    def handle_startendtag(self, tag: str, attrs: object) -> None:
        pass  # closes itself, as the shapes in a plot do

    def handle_endtag(self, tag: str) -> None:
        assert self._open.pop() == tag

    def handle_data(self, data: str) -> None:
        if self._open and self._open[-1] == "td":
            self.cells[-1] += data


def _page(tmp_path: Path, *groups: Metrics, questions: int = 30) -> str:
    file = tmp_path / "report.html"
    write_report(
        file,
        groups,
        runs=500,
        questions=questions,
        seed=1,
        snapshot=DEFAULT_SNAPSHOT,
        results_sha256="abc",
    )
    return file.read_text("utf-8")


def test_the_report_shows_each_value_against_its_target(tmp_path: Path) -> None:
    page = _page(tmp_path, _group((FEW, BAD, GOOD), bias=-6, error=7.5))
    cells = _Tables(page).cells
    summary = ["random", "40", "-6.00 ✗ misses", "7.50 ✓", "-9.00", "21", "75%", "2 of 2"]
    summary += ["1 of 2 ✗ misses", "1"]
    summary += ["35.0", "5.0", "20.8", "7"]  # 5 topics 85 points off, 200 off by 35 and 200 by 5
    assert cells[:14] == summary
    assert cells[14:] == [
        *("random", "15.0%", "100.0%", "5", "too few topics"),
        *("random", "45.0%", "80.0%", "200", "+35.0 ✗ misses"),
        *("random", "75.0%", "70.0%", "200", "-5.0 ✓"),
    ]


def test_the_report_does_not_judge_what_it_cannot(tmp_path: Path) -> None:
    cells = _Tables(_page(tmp_path, _group((FEW,), median=None))).cells
    assert cells[5] == "–"
    assert cells[7:13] == ["2 of 2", "0 of 0, open", "1", "35.0", "5.0", "85.0"]


@pytest.mark.parametrize(
    ("questions", "judged"), [(24, False), (25, True), (40, True), (41, False)]
)
def test_only_interviews_of_about_30_minutes_are_judged_against_t2(
    tmp_path: Path, questions: int, judged: bool
) -> None:
    page = _page(tmp_path, _group((GOOD,)), questions=questions)
    assert _Tables(page).cells[2:4] == (["+1.00 ✓", "2.00 ✓"] if judged else ["+1.00", "2.00"])
    assert ("Not evaluated here" in page) != judged


def test_the_report_compares_estimated_and_needed_questions(tmp_path: Path) -> None:
    estimates = (EstimateMetrics(0, 9, 34, 24, 6, 58.4), EstimateMetrics(10, 8, None, 31, None, 0))
    page = _page(tmp_path, _group((GOOD,), estimates=estimates))
    assert "<h3>Estimated questions to 90</h3>" in page
    assert _Tables(page).cells[14:28] == [
        *("random", "0", "9", "34", "24", "6", "58%"),
        *("random", "10", "8", "never", "31", "–", "0%"),
    ]
    assert "<h3>Estimated questions" not in _page(tmp_path, _group((GOOD,)))


def test_all_profiles_together_are_not_judged_against_t2(tmp_path: Path) -> None:
    cells = _Tables(_page(tmp_path, _group((GOOD,), profile=ALL_PROFILES))).cells
    assert cells[2:4] == ["+1.00", "2.00"]


def test_a_plot_has_a_dot_for_each_band_at_its_place(tmp_path: Path) -> None:
    page = _page(tmp_path, _group((FEW, BAD, GOOD)))
    dots = re.findall(r'<circle class="(\w+)" cx="([\d.]+)" cy="([\d.]+)"', page)
    # The plot goes from 40 to 220 across, and from 188 (0%) up to 8 (100%).
    assert dots == [("few", "67.0", "8.0"), ("data", "121.0", "44.0"), ("data", "175.0", "62.0")]


def test_run_writes_a_report_that_needs_no_other_file(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["harness", "run", "--runs", "10", "--questions", "8"]) == 0
    file = isolated_home / "ai-interviewer-data" / "harness" / "report.html"
    assert f"Report: {file}" in capsys.readouterr().out
    page = file.read_text("utf-8")
    assert "10 simulated interviews of up to 8 questions" in page
    assert "scored with priors v2 and calibration v2." in page
    assert page.count("<svg") == len(POLICIES) * (len(PROFILES) + 1)
    assert all(f"Policy: {policy}" in page for policy in POLICIES)
    assert not re.search(r"https?:|<script|<link|src=", page)
    _Tables(page)
    results = file.with_name("results.jsonl").read_bytes()
    assert hashlib.sha256(results).hexdigest() in page
    log = isolated_home / "ai-interviewer-data" / "logs" / "interviewer.log"
    last = json.loads(log.read_text("utf-8").splitlines()[-1])
    assert (last["event"], last["groups"]) == ("harness.report.written", 16)


def test_without_held_out_runs_the_earlier_report_is_replaced_by_a_reason(
    isolated_home: Path,
) -> None:
    file = isolated_home / "ai-interviewer-data" / "harness" / "report.html"
    for runs in ("8", "7"):
        assert main(["harness", "run", "--runs", runs, "--questions", "1"]) == 0
    page = file.read_text("utf-8")
    assert "It takes at least 8 runs" in page
    assert "<table" not in page


def test_a_report_that_cannot_be_written_is_reported(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = isolated_home / "ai-interviewer-data" / "harness" / "report.html"
    file.mkdir(parents=True)
    assert main(["harness", "run", "--runs", "1", "--questions", "1"]) == 1
    assert f"cannot write {file}" in capsys.readouterr().err
    assert not file.with_name("results.jsonl").exists()  # no results without their report
