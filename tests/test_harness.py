import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from threading import Thread
from typing import Any

import pytest

from interviewer.accuracy import LATEST_PRIORS, ScoringSnapshot, accuracy
from interviewer.cli import main
from interviewer.harness import HarnessError, RunResult, publishing, run_batch, split_of
from interviewer.harness_report import keep_tier1
from interviewer.policy import POLICIES, PolicyRun
from interviewer.score import Grade, mastery_score, topic_scores
from interviewer.simulate import PROFILES, SimulatedCandidate, simulate
from interviewer.tree import TopicTree, synthetic_tree

QUESTIONS = 30


def _results_file(home: Path) -> Path:
    return home / "ai-interviewer-data" / "harness" / "results.jsonl"


def _rows(home: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in _results_file(home).read_text("utf-8").splitlines()]


def _log(home: Path) -> list[dict[str, Any]]:
    text = (home / "ai-interviewer-data" / "logs" / "interviewer.log").read_text("utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _again(result: RunResult) -> tuple[TopicTree, SimulatedCandidate, dict[str, Grade]]:
    """The same interview, worked out apart from the harness, from the seed in its result."""
    tree = synthetic_tree(result.seed)
    (candidate,) = simulate(tree, result.profile, 1, result.seed)
    policy = POLICIES[result.policy]
    run = PolicyRun(policy, tree, result.seed, result.questions, result.snapshot)
    grades: dict[str, Grade] = {}
    for _ in range(result.questions):
        if run.move is None:
            break
        claim = run.move.claim_id
        grades[claim] = candidate.grades[claim]
        run.answer(grades[claim])
    return tree, candidate, grades


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("profile", PROFILES)
def test_a_result_holds_the_scores_and_both_references(policy: str, profile: str) -> None:
    for result in run_batch(policy, profile, 5, QUESTIONS, 1):
        tree, candidate, grades = _again(result)
        scores = topic_scores(tree, grades)
        assert result.asked == len(grades) <= QUESTIONS
        assert result.mastery == mastery_score(scores)
        assert result.accuracy == accuracy(scores).score
        assert result.true_mastery == mastery_score(topic_scores(tree, candidate.truth))

        values = {"Not met": 0, "Partially met": 50, "Met": 100, "Not answered": 0}
        reached = {
            topic.id: topic
            for _, topic in tree.walk()
            if any(claim.id in grades for claim in topic.claims)
        }
        assert [topic.topic for topic in result.topics] == list(reached)
        certain = [topic.certain for topic in accuracy(scores).topics]
        assert [topic.certain for topic in result.topics] == certain
        for topic in result.topics:
            pool = [candidate.grades[claim.id] for claim in reached[topic.topic].claims]
            assert topic.pool_score == pytest.approx(sum(values[g] for g in pool) / len(pool))
            assert sum(topic.pool_counts) == len(pool)
            assert all(a <= b for a, b in zip(topic.counts, topic.pool_counts, strict=True))
        # Topics that were not reached count 0 in the sampling reference.
        expected = sum(topic.points * topic.pool_score / 100 for topic in result.topics)
        assert result.sampling_reference == pytest.approx(expected)
        answered = {c.id: candidate.full_grades[c.id] for t in reached.values() for c in t.claims}
        assert result.answered_reference == mastery_score(topic_scores(tree, answered))
        assert (result.answered_reference > result.sampling_reference) == (profile == "evasive")


def test_an_interview_that_asks_everything_scores_its_sampling_reference() -> None:
    for result in run_batch("goal_default", "random", 10, 10_000, 1):
        assert result.topics
        for topic in result.topics:
            if topic.counts == topic.pool_counts:
                assert (topic.score, topic.accuracy) == (topic.pool_score, 100)
        if all(topic.counts == topic.pool_counts for topic in result.topics):
            assert result.mastery == result.sampling_reference


def test_a_topic_with_no_usable_answer_was_reached_and_scores_0() -> None:
    skipped = 0
    for result in run_batch("adaptive", "evasive", 20, 1, 1):
        [topic] = result.topics
        _, _, grades = _again(result)
        if list(grades.values()) == ["Not answered"]:
            skipped += 1
            assert (topic.counts, result.mastery) == ((1, 0, 0), 0)
            assert result.accuracy > 0
    assert skipped


@pytest.mark.parametrize("policy", POLICIES)
def test_the_questions_to_the_target_are_those_until_the_score_first_reached_it(
    policy: str,
) -> None:
    found = set()
    for profile in ("details_without_core", "evasive"):
        for result in run_batch(policy, profile, 10, QUESTIONS, 1):
            tree, _, grades = _again(result)
            answers = list(grades.items())
            scores = [
                accuracy(topic_scores(tree, dict(answers[:asked]))).score
                for asked in range(1, len(answers) + 1)
            ]
            first = next((n for n, score in enumerate(scores, 1) if score >= 90), None)
            assert result.questions_to_target == first
            found.add(first is None)
    assert found == {True, False}


def test_the_split_is_70_to_30_and_does_not_move_with_the_number_of_runs() -> None:
    held_out = [run for run in range(1, 101) if split_of(run) == "held_out"]
    assert len(held_out) == 30
    assert held_out[:4] == [8, 9, 10, 18]
    few = list(run_batch("goal_default", "random", 10, 5, 1))
    more = list(run_batch("goal_default", "random", 20, 5, 1))
    assert [replace(result, batch_runs=10) for result in more[:10]] == few


def test_training_and_held_out_runs_share_no_tree_or_candidate() -> None:
    seeds: dict[str, set[int]] = {"training": set(), "held_out": set()}
    for policy in POLICIES:
        for profile in ("core_only", "random"):
            for result in run_batch(policy, profile, 10, 1, 1):
                seeds[result.split].add(result.seed)
    assert (len(seeds["training"]), len(seeds["held_out"])) == (7, 3)
    assert not seeds["training"] & seeds["held_out"]


def test_another_seed_shares_no_run() -> None:
    first, second = (
        {result.seed for result in run_batch("goal_default", "random", 10, 1, seed)}
        for seed in (1, 2)
    )
    assert len(first) == len(second) == 10
    assert not first & second


def test_every_tree_has_the_size_that_the_error_target_is_about() -> None:
    results = list(run_batch("goal_default", "random", 20, 1, 1))
    for result in results:
        assert result.tree_topics == sum(1 for _ in synthetic_tree(result.seed).walk()) <= 60
    assert len({result.tree_topics for result in results}) > 5


def test_run_saves_one_row_for_each_run_and_prints_the_averages(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["harness", "run", "--runs", "10", "--questions", "8"]) == 0
    output = capsys.readouterr().out
    rows = _rows(isolated_home)
    assert len(rows) == 10 * len(POLICIES) * len(PROFILES)
    assert {(row["policy"], row["profile"]) for row in rows} == {
        (policy, profile) for policy in POLICIES for profile in PROFILES
    }
    assert sum(row["split"] == "held_out" for row in rows) == 0.3 * len(rows)
    assert rows[0]["snapshot"]["priors"] == LATEST_PRIORS
    for row in rows:
        points = sum(topic["points"] for topic in row["topics"])
        certainty = sum(topic["points"] * topic["accuracy"] for topic in row["topics"])
        assert row["accuracy"] == pytest.approx(certainty / points if points else 0)
    assert "Training: 7, held out: 3" in output
    first = [row for row in rows if (row["policy"], row["profile"]) == ("adaptive", "core_only")]
    names = ("asked", "mastery", "sampling_reference", "true_mastery", "accuracy")
    (line,) = [line for line in output.splitlines() if line.startswith("adaptive      core_only ")]
    printed = [float(number) for number in line.split()[2:]]
    assert printed == pytest.approx(
        [sum(row[name] for row in first) / 10 for name in names], abs=0.051
    )
    assert str(_results_file(isolated_home)) in output


def test_the_same_run_saves_the_same_file(isolated_home: Path) -> None:
    command = ["harness", "run", "--profile", "random", "--runs", "3"]
    assert main(command) == 0
    before = _results_file(isolated_home).read_bytes()
    assert main(command) == 0
    assert _results_file(isolated_home).read_bytes() == before


def test_run_logs_each_batch_and_no_single_interview(isolated_home: Path) -> None:
    command = ["harness", "run", "--policy", "adaptive", "--runs", "3", "--profile"]
    assert main([*command, "random"]) == 0
    events = [entry["event"] for entry in _log(isolated_home)]
    assert events[-3:] == ["harness.batch.start", "harness.batch.end", "harness.report.written"]
    assert not {"policy.move", "estimate.update"} & set(events)
    end = _log(isolated_home)[-2]
    assert (end["policy"], end["profile"], end["runs"]) == ("adaptive", "random", 3)
    assert end["seconds"] > 0


@pytest.mark.parametrize(
    ("questions", "priors", "calibration"),
    [("8", "v2", "v2"), ("30", "v1", "none"), ("30", "v2", "none"), ("30", "uniform", "none")],
)
def test_a_run_can_be_replayed_with_its_settings(
    questions: str,
    priors: str,
    calibration: str,
    isolated_home: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    choice = ["--policy", "adaptive", "--profile", "evasive", "--questions", questions]
    choice += ["--priors", priors, "--calibration", calibration]
    assert main(["harness", "run", *choice, "--runs", "2"]) == 0
    row = _rows(isolated_home)[1]
    assert row["snapshot"]["priors"] == priors
    capsys.readouterr()
    assert main(["harness", "replay", *choice, "--seed", str(row["seed"])]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == f"Asked: {row['asked']} of {questions} questions"
    asked = [line.split()[1].split("-")[0] for line in lines[3:-1]]
    assert {topic["topic"]: sum(topic["counts"]) for topic in row["topics"]} == {
        topic: asked.count(topic) for topic in asked
    }


def test_an_unfinished_run_keeps_the_earlier_results(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main(["harness", "run", "--runs", "1", "--questions", "1"]) == 0
    before = _results_file(isolated_home).read_bytes()

    def stop(*_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("interviewer.harness.simulate", stop)
    assert main(["harness", "run", "--runs", "2", "--questions", "1"]) == 130
    assert _results_file(isolated_home).read_bytes() == before
    left = {file.name for file in _results_file(isolated_home).parent.iterdir()}
    assert left == {"results.jsonl", "report.html", "publishing.lock"}


def test_overlapping_runs_publish_complete_pairs(tmp_path: Path) -> None:
    files = (tmp_path / "results.jsonl", tmp_path / "report.html")
    first, second = publishing(*files, keep_tier1), publishing(*files, keep_tier1)
    for run, name in ((first, "first"), (second, "second")):
        for file in run.__enter__():
            file.write_text(name)
    assert not any(file.exists() for file in files)
    first.__exit__(None, None, None)
    assert [file.read_text() for file in files] == ["first", "first"]
    second.__exit__(None, None, None)
    assert [file.read_text() for file in files] == ["second", "second"]
    assert set(tmp_path.iterdir()) == {*files, tmp_path / "publishing.lock"}


def _publish(files: tuple[Path, Path], text: str) -> None:
    with publishing(*files, keep_tier1) as new_files:
        for file in new_files:
            file.write_text(text)


def test_a_run_cannot_publish_between_the_two_files_of_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = (tmp_path / "results.jsonl", tmp_path / "report.html")
    second = Thread(target=_publish, args=(files, "second"))
    replace = Path.replace

    def let_the_second_in(self: Path, target: Path) -> Path:
        moved = replace(self, target)
        if target == files[0] and target.read_text() == "first":
            second.start()
            second.join(0.5)  # without a lock, it is done long before this
            assert second.is_alive()
            assert target.read_text() == "first"
        return moved

    monkeypatch.setattr(Path, "replace", let_the_second_in)
    _publish(files, "first")
    second.join(10)
    assert [file.read_text() for file in files] == ["second", "second"]


def test_a_run_that_cannot_get_the_lock_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = (tmp_path / "results.jsonl", tmp_path / "report.html")
    _publish(files, "earlier")
    monkeypatch.setattr("interviewer.locks.LOCK_SECONDS", 0)
    with closing(sqlite3.connect(tmp_path / "publishing.lock", isolation_level=None)) as other:
        other.execute("BEGIN EXCLUSIVE")
        with pytest.raises(HarnessError, match="cannot lock .*publishing.lock"):
            _publish(files, "new")
    assert [file.read_text() for file in files] == ["earlier", "earlier"]


def test_a_report_that_cannot_be_published_leaves_no_earlier_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results_file, report_file = tmp_path / "results.jsonl", tmp_path / "report.html"
    results_file.write_text("earlier")
    report_file.write_text("earlier")
    replace = Path.replace

    def fail_on_report(self: Path, target: Path) -> Path:
        if target == report_file:
            raise PermissionError(13, "Permission denied", str(self), None, str(target))
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_on_report)
    with pytest.raises(HarnessError, match="report.html: Permission denied"):
        with publishing(results_file, report_file, keep_tier1) as files:
            for file in files:
                file.write_text("new")
    assert results_file.read_text() == "new"
    assert set(tmp_path.iterdir()) == {results_file, tmp_path / "publishing.lock"}


def test_results_that_cannot_be_written_are_reported(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = _results_file(isolated_home)
    file.mkdir(parents=True)
    assert main(["harness", "run", "--runs", "1", "--questions", "1"]) == 1
    assert f"cannot write {file}" in capsys.readouterr().err


@pytest.mark.parametrize("runs", ["0", "-1", "1.5", "1000001"])
def test_a_wrong_number_of_runs_is_refused(runs: str) -> None:
    with pytest.raises(SystemExit):
        main(["harness", "run", "--runs", runs])


def test_the_priors_change_the_accuracy_and_the_questions_of_the_adaptive_policy() -> None:
    uniform = ScoringSnapshot(priors="uniform")
    for policy, same_questions in (("adaptive", False), ("goal_default", True)):
        before = list(run_batch(policy, "core_only", 5, QUESTIONS, 1, uniform))
        after = list(run_batch(policy, "core_only", 5, QUESTIONS, 1))
        assert all(a.accuracy != b.accuracy for a, b in zip(before, after, strict=True))
        counts = [[[t.counts for t in run.topics] for run in runs] for runs in (before, after)]
        assert (counts[0] == counts[1]) == same_questions
