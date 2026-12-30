"""`interviewer audit verify`: the saved scores come out again, and any difference is named."""

import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from test_grader import Grade as RunGrader
from test_grader import Grader, ask, grade, graded, silence  # noqa: F401
from test_interview_store import (  # noqa: F401
    events,
    interview,
    models,
    settings,
    workspace,
)
from test_priors import _results, _row

import interviewer
from interviewer.accuracy import CALIBRATIONS, LATEST_PRIORS, PRIORS
from interviewer.calibration import Step
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.estimate import GradePrior
from interviewer.final_scores import current_runtime
from interviewer.gate import SCORES_FILE, run_gate
from interviewer.interview_store import INFO_FILE, POLICY_FILE, TRANSCRIPT_FILE, Interview
from interviewer.scoring_inputs import GRADING_FILE, INPUTS_FILE
from interviewer.verify import Difference, verify_scores


@pytest.fixture
def scored(interview: Interview, grade: RunGrader) -> Path:  # noqa: F811
    """The folder of an interview with scores that are not at an end of the scale."""
    ask(interview, "A-c1", "It caches it.")
    ask(interview, "A-c2")
    silence(interview)
    ask(interview, "B-c1", "It caches it, I guess.")
    interview.finish("user")
    split = [graded(name, (2, "caches it")) for name in ("Met", "Partially met", "Not met")]
    assert grade(Grader(*split)) == 0
    run_gate(interview.folder)
    return interview.folder


def change(file: Path, edit: Callable[[Any], None]) -> None:
    data = json.loads(file.read_text("utf-8"))
    edit(data)
    file.write_text(json.dumps(data), "utf-8")


def contents(folder: Path) -> dict[str, bytes]:
    return {file.name: file.read_bytes() for file in folder.iterdir()}


def test_a_finished_interview_is_identical_and_nothing_is_changed(
    scored: Path,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = contents(scored)
    capsys.readouterr()
    assert main(["audit", "verify", str(scored)]) == 0
    assert contents(scored) == before
    output = capsys.readouterr().out
    scores = json.loads(before[SCORES_FILE])
    assert f"3 claims with a grade, {len(scores['topics'])} topics\n" in output
    assert "priors v2, calibration v2, delta 10\n" in output
    assert f"Mastery Score: {scores['mastery']:.2f}\n" in output
    assert f"Accuracy Score: {scores['accuracy']:.2f}\nidentical: " in output
    assert not re.search("provisional|from version|runtime", output)
    (event,) = events(settings, "audit.verify")
    assert (event["level"], event["differences"]) == ("INFO", 0)
    assert event["topics"] == len(scores["topics"])


def test_an_old_interview_is_identical_after_the_priors_are_refit(
    scored: Path,
    settings: Settings,  # noqa: F811
    isolated_home: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    results = _results(isolated_home, _row(count=500))
    assert main(["harness", "fit"]) == 0
    # The next version of the app, which comes with the priors of that fit.
    app = isolated_home / "next" / "interviewer"
    shutil.copytree(Path(interviewer.__file__).parent, app)
    number = len(PRIORS)  # "uniform" has no file
    newest = app / "accuracy_priors" / f"accuracy_priors_v{number}.json"
    assert not newest.exists()
    shutil.copy(results.with_name("priors.json"), newest)

    def next_app(*command: str) -> str:
        # Before the installed app, which would be found first otherwise.
        code = f"import sys; sys.path.insert(0, {str(app.parent)!r})\n"
        code += "from interviewer.cli import main; sys.exit(main(sys.argv[1:]))"
        result = subprocess.run(
            [sys.executable, "-c", code, *command], capture_output=True, text=True, timeout=60
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    assert f"The app still uses priors v{number}\n" in next_app("harness", "fit")
    assert LATEST_PRIORS != f"v{number}"
    output = next_app("audit", "verify", str(scored))
    assert "priors v2, calibration v2, delta 10\n" in output
    assert "\nidentical: " in output


def test_priors_that_were_changed_afterwards_are_found(
    scored: Path,
    settings: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    saved = json.loads((scored / SCORES_FILE).read_bytes())
    monkeypatch.setitem(PRIORS, "v2", {1: GradePrior(5, 1, 1)})
    capsys.readouterr()
    assert main(["audit", "verify", str(scored)]) == 1
    captured = capsys.readouterr()
    chance = saved["topics"][0]["accuracy"]["raw_chance"]
    assert f"topics[1 A].accuracy.raw_chance: saved {chance}, worked out 0." in captured.out
    assert "topics[1 A].accuracy.prior[1]: saved " in captured.out
    assert "identical" not in captured.out
    assert "Differences: " in captured.err and "other runtime" not in captured.err
    # The Mastery Score has no part in it.
    names = {difference.name for difference in verify_scores(scored).differences}
    assert not [name for name in names if "mastery" in name or name.endswith(".score")]
    assert events(settings, "audit.verify")[0]["level"] == "WARNING"


def test_a_calibration_that_was_changed_afterwards_is_found(
    scored: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    changed = replace(CALIBRATIONS["v2"], steps=(Step(0, 0.123),))
    monkeypatch.setitem(CALIBRATIONS, "v2", changed)
    found = {difference.name: difference.now for difference in verify_scores(scored).differences}
    assert found["topics[1 A].accuracy.chance"] == "0.123"
    assert "topics[1 A].accuracy.raw_chance" not in found
    assert "accuracy" in found


def test_even_the_last_digit_of_a_saved_number_counts(scored: Path) -> None:
    file = scored / SCORES_FILE
    chance = json.loads(file.read_bytes())["topics"][0]["accuracy"]["raw_chance"]

    def edit(scores: Any) -> None:
        scores["topics"][0]["accuracy"]["raw_chance"] = chance + 1e-16
        scores["topics"][1]["score"] = 1.0

    change(file, edit)
    first, second = verify_scores(scored).differences
    assert chance + 1e-16 != chance
    name = "topics[1 A].accuracy.raw_chance"
    assert first == Difference(name, repr(chance + 1e-16), repr(chance))
    assert (second.name, second.saved) == ("topics[2 A.1].score", "1.0")


@pytest.mark.parametrize("runtime", ["CPython 3.12.1 64bit, Windows AMD64", None])
def test_another_runtime_is_told_apart_from_a_difference(
    scored: Path,
    settings: Settings,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    runtime: str | None,
) -> None:
    def other_runtime(scores: Any) -> None:
        assert scores.pop("runtime") == current_runtime()
        if runtime:  # else as in a file from before it was saved
            scores["runtime"] = runtime

    change(scored / SCORES_FILE, other_runtime)
    capsys.readouterr()
    assert main(["audit", "verify", str(scored)]) == 0
    output = capsys.readouterr().out
    named = runtime or "one that it does not name"
    assert f"Another runtime: scores.json is from {named}\n  This is {current_runtime()}." in output
    assert "\nidentical: " in output

    def last_digit(scores: Any) -> None:
        scores["topics"][0]["accuracy"]["raw_chance"] += 1e-16

    # Still a difference, but one that the runtime can explain.
    change(scored / SCORES_FILE, last_digit)
    assert main(["audit", "verify", str(scored)]) == 1
    captured = capsys.readouterr()
    assert "topics[1 A].accuracy.raw_chance: saved " in captured.out
    assert "Differences: 1. Those only in the last digits can come from" in captured.err
    logged = [(e["differences"], e["same_runtime"]) for e in events(settings, "audit.verify")]
    assert logged == [(0, False), (1, False)]


def test_entries_that_were_added_or_removed_are_found(scored: Path) -> None:
    def edit(scores: Any) -> None:
        scores["topics"].append(scores["topics"][0])  # the same topic twice
        del scores["claims"][-1]
        scores["leaks"] = None

    change(scored / SCORES_FILE, edit)
    found = {difference.name: difference for difference in verify_scores(scored).differences}
    topics = len(json.loads((scored / SCORES_FILE).read_bytes())["topics"])
    assert found[f"topics[{topics} A].points"].now == "nothing"
    assert found["claims[3 B-c1].grade"].saved == "nothing"
    assert (found["leaks"].saved, found["leaks"].now) == ("null", "[]")


def test_a_grade_that_was_changed_afterwards_is_found(scored: Path) -> None:
    file = scored / INPUTS_FILE
    text = file.read_text("utf-8")
    file.write_text(text.replace('"grade":"Met"', '"grade":"Not met"'), "utf-8")
    names = {difference.name for difference in verify_scores(scored).differences}
    assert {"mastery", "exact_mastery", "claims[3 B-c1].grade"} <= names
    assert any(re.fullmatch(r"topics\[\d+ B\]\.score", name) for name in names)


def test_provisional_scores_can_be_identical_too(
    scored: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = scored / INPUTS_FILE
    lines = file.read_text("utf-8").splitlines()
    file.write_text("\n".join(lines[1:]), "utf-8")
    run_gate(scored)

    def edit(scores: Any) -> None:  # as another version of the app would have it
        scores["version"] = "0.0.1"
        scores["problems"][0]["reason"] = "other words"

    change(scored / SCORES_FILE, edit)
    capsys.readouterr()
    assert main(["audit", "verify", str(scored)]) == 0
    output = capsys.readouterr().out
    assert "scores.json is from version 0.0.1 of the app, this is " in output
    assert "The scores in scores.json are provisional.\n" in output
    assert "\nidentical: " in output


def _remove(name: str) -> Callable[[Path], None]:
    return lambda folder: (folder / name).unlink()


def _damage(folder: Path) -> None:
    (folder / SCORES_FILE).write_text('{"interview": 1}', "utf-8")


def _unreadable(folder: Path) -> None:
    (folder / SCORES_FILE).unlink()
    (folder / SCORES_FILE).mkdir()


def _graded_again(folder: Path) -> None:
    change(folder / GRADING_FILE, lambda grading: grading.update(ended="2027-01-01T00:00:00Z"))


def _older_rule(folder: Path) -> None:
    change(folder / INFO_FILE, lambda info: info["snapshot"].update(rule="older"))


def _asked_twice(folder: Path) -> None:
    file = folder / POLICY_FILE
    file.write_bytes(file.read_bytes().replace(b"A-c2", b"A-c1"))


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (_remove(SCORES_FILE), "There is no .*scores.json: run `interviewer gate` first"),
        (_damage, "scores.json: it is damaged:"),
        (_unreadable, "cannot read .*scores.json: "),
        (_graded_again, "are not those that scores.json is from: run `interviewer gate` first"),
        (_older_rule, "This version of the app cannot score .*rule must be one of"),
        (_asked_twice, "cannot be worked out again:\n(.*\n)*.*more than one move for: A-c1"),
        (_remove(TRANSCRIPT_FILE), "cannot read it"),
        (_remove(INFO_FILE), "cannot read it"),
    ],
)
def test_scores_that_cannot_be_compared_are_explained(
    scored: Path,
    spoil: Callable[[Path], None],
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    spoil(scored)
    capsys.readouterr()
    assert main(["audit", "verify", str(scored)]) == 1
    captured = capsys.readouterr()
    assert "identical" not in captured.out
    assert re.search(message, captured.err), captured.err
