"""Command line entry point for ``interviewer``."""

import argparse
import asyncio
import hashlib
import io
import logging
import math
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import get_args

from interviewer import __version__
from interviewer.accuracy import (
    CALIBRATIONS,
    DEFAULT_SNAPSHOT,
    LATEST_PRIORS,
    PRIORS,
    ScoringSnapshot,
    accuracy,
    latest_calibration,
)
from interviewer.agent_sdk import AgentSdkClient
from interviewer.ask import claim_sources
from interviewer.audit import AUDIT_FILES, CHECKS_FILE
from interviewer.calibration import NOT_CALIBRATED
from interviewer.calibration_fit import fit_calibration
from interviewer.capacity import capacity_spike
from interviewer.config import ConfigError, LoadedConfig, Settings, load_config
from interviewer.final_scores import FinalScores
from interviewer.gate import SCORES_FILE, GateResult, run_gate
from interviewer.grader import NotRegraded, grade_interview, regrade
from interviewer.harness import (
    MAX_RUNS,
    HarnessError,
    RunResult,
    changing_report,
    publishing,
    save_batches,
    split_of,
)
from interviewer.harness_report import keep_tier1, write_report, write_tier1
from interviewer.harness_results import FitError, Source, save_fit
from interviewer.ingest import TEXT_SUFFIXES, ContentError, ingest
from interviewer.interview_store import InterviewError, load_interview
from interviewer.logs import log_event, setup_logging
from interviewer.measure import measure_interview
from interviewer.metrics import (
    MAX_BAND_GAP,
    MAX_BIAS,
    MAX_ERROR,
    MIN_BAND_TOPICS,
    T2_QUESTIONS,
    T2_TOPICS,
    GroupedMetrics,
    Metrics,
)
from interviewer.model import ModelClient, ModelError, Reply
from interviewer.model_config import ModelConfig, load_model_config
from interviewer.policy import POLICIES, PolicyRun
from interviewer.prior_fit import fit_results, shown
from interviewer.reference import Entry, Reference, make_reference
from interviewer.report import REPORT_FILE
from interviewer.results import interview_names
from interviewer.role_check import CHECKED_ROLES, check_roles, with_candidates
from interviewer.score import (
    Grade,
    GradesError,
    load_grades,
    mastery_score,
    reported_mastery,
    reported_reach,
    topic_scores,
)
from interviewer.scoring_inputs import GRADING_FILE, INPUTS_FILE
from interviewer.server import ServerError, serve
from interviewer.simulate import PROFILES, simulate
from interviewer.speech import (
    MODEL,
    SECOND,
    SpeechError,
    Transcription,
    as_spoken,
    key_terms,
    load_speech,
    read_recording,
)
from interviewer.spike import questions_spike, session_spike
from interviewer.summaries import summarize
from interviewer.tier1 import RIGHT_GRADE, assign, open_answerer
from interviewer.tier1_interview import SavedInterview, comparable, run_interview
from interviewer.topic_build import build_topics
from interviewer.topic_plan import Plan, plan_topics
from interviewer.transcript_page import PAGE_FILE
from interviewer.tree import (
    DEFAULT_SHARES,
    TopicTree,
    TreeError,
    level_shares,
    load_tree,
    shape_problems,
    synthetic_tree,
    topic_weights,
)
from interviewer.tree_edit import TREE_FILE, read_usable_tree
from interviewer.turns import SpokenTurn, load_vad
from interviewer.usage import CappedModelClient, CapReached, calls_today
from interviewer.verify import verify_scores

ASK_SYSTEM_PROMPT = "Answer the user's question in plain text."


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="interviewer",
        description="AI Interviewer: scores how well you understand a body of content.",
    )
    parser.add_argument("--version", action="version", version=f"interviewer {__version__}")
    commands = parser.add_subparsers(dest="command", title="commands")
    config = commands.add_parser("config", help="look at the settings")
    config_commands = config.add_subparsers(dest="config_command", required=True)
    config_commands.add_parser("show", help="print the settings in effect and their sources")
    config_commands.add_parser("models", help="print each role's Claude model and the usage caps")
    commands.add_parser("serve", help="start the app and open it in the browser")
    ask = commands.add_parser("ask", help="ask Claude one question, to check that it works")
    ask.add_argument("prompt", type=_prompt, help="the question, in quotes")
    spike = commands.add_parser("spike", help="measure how fast Claude works on this computer")
    spike_commands = spike.add_subparsers(dest="spike_command", required=True)
    spike_commands.add_parser(
        "session", help="time 10 turns in one session and an interrupt (11 Claude calls)"
    )
    capacity = spike_commands.add_parser(
        "capacity",
        help="measure what a topic build, an interview and its grading use of your Claude plan "
        "(150 to 175 Claude calls)",
    )
    capacity.add_argument(
        "repo",
        type=Path,
        help="the folder of a git repository; the text files git tracks in it are sent to Claude",
    )
    questions = spike_commands.add_parser(
        "questions",
        help="answer some questions about your content in the console, to see how Claude asks and "
        "grades (1 Claude call for each answer, up to 3 answers to a question, and 1 to start)",
    )
    questions.add_argument("workspace", type=Path, help="the workspace folder, with a topic tree")
    questions.add_argument(
        "--questions", type=_count, default=5, help="how many questions (default: 5)"
    )
    content = commands.add_parser(
        "ingest", help="read a repository, a zip file or a folder of documents, or read it again"
    )
    content.add_argument(
        "path",
        type=Path,
        help=f"the folder, a .zip file, or one file of code or text ({', '.join(TEXT_SUFFIXES)})",
    )
    topics = commands.add_parser("topics", help="find the topics of content that was read")
    topics_commands = topics.add_subparsers(dest="topics_command", required=True)
    summaries = topics_commands.add_parser(
        "summarize", help="have Claude sum up each part (1 Claude call for each new part)"
    )
    plan = topics_commands.add_parser(
        "plan", help="have Claude plan the tree of topics (also sums up parts that are new)"
    )
    build = topics_commands.add_parser(
        "build",
        help="have Claude write the topic tree with its claims, topics.json (also makes the "
        "summaries and the plan that are missing)",
    )
    for command in (summaries, plan, build):
        command.add_argument(
            "workspace", type=Path, help="the workspace folder that ingest printed"
        )
    tree = commands.add_parser("tree", help="look at a topic tree")
    tree_commands = tree.add_subparsers(dest="tree_command", required=True)
    check = tree_commands.add_parser("check", help="report what is wrong with the tree's shape")
    check.add_argument("file", type=Path, help="the topics.json file")
    weights = tree_commands.add_parser("weights", help="print how much each topic counts")
    weights.add_argument("file", type=Path, help="the topics.json file")
    score = commands.add_parser(
        "score", help="work out the Mastery and Accuracy Scores from grades"
    )
    score.add_argument("tree", type=Path, help="the topics.json file")
    score.add_argument("grades", type=Path, help="the JSON file with the grade of each claim")
    grade = commands.add_parser(
        "grade",
        help="have Claude grade an interview that is over (3 Claude calls for each claim with an "
        "answer, 1 for the scores and 1 for the leak check)",
    )
    grade.add_argument("interview", type=Path, help="the folder of the interview")
    gate = commands.add_parser(
        "gate",
        help="check the grades of an interview and work out its scores (Claude calls only if a "
        "grade is rejected: 1 to make it again, and 1 for the scores)",
    )
    gate.add_argument("interview", type=Path, help="the folder of the interview")
    audit = commands.add_parser("audit", help="check the saved scores of an interview")
    audit_commands = audit.add_subparsers(dest="audit_command", required=True)
    verify = audit_commands.add_parser(
        "verify",
        help="work out the scores again from the saved grades and report any difference",
    )
    verify.add_argument("interview", type=Path, help="the folder of the interview")
    transcribe = commands.add_parser(
        "transcribe", help="turn a recording into text while it plays, as in a spoken answer"
    )
    transcribe.add_argument(
        "recording", type=Path, help="a WAV file: 16-bit sound of one channel at 16000 Hz"
    )
    transcribe.add_argument(
        "--tree", type=Path, help="a topics.json file, whose terms Whisper should expect"
    )
    transcribe.add_argument(
        "--pause-ms",
        type=_count,
        help="milliseconds of silence that end an answer (default: the setting turn_pause_ms)",
    )
    transcribe.add_argument(
        "--hold",
        type=_seconds,
        nargs=2,
        metavar=("FROM", "TO"),
        default=(0.0, 0.0),
        help="as if you held the key to keep talking between these seconds of the recording",
    )
    transcribe.add_argument(
        "--end-at",
        type=_seconds,
        metavar="SECOND",
        default=math.inf,
        help="as if you pressed the key that ends the answer at this second of the recording",
    )
    measure = commands.add_parser("measure", help="measure the app against its targets")
    measure_commands = measure.add_subparsers(dest="measure_command", required=True)
    measured = measure_commands.add_parser(
        "interview", help="print what an interview shows about the exit criteria of milestone M1"
    )
    measured.add_argument(
        "interview", type=Path, nargs="?", help="its folder (default: the newest interview)"
    )
    end = commands.add_parser(
        "end", help="confirm that an interview is over, if the app crashed during it"
    )
    end.add_argument("interview", type=Path, help="the folder of the interview")
    harness = commands.add_parser("harness", help="test the scores on made up candidates")
    harness_commands = harness.add_subparsers(dest="harness_command", required=True)
    simulation = harness_commands.add_parser(
        "simulate", help="make up candidates of one kind and print how much they know"
    )
    simulation.add_argument(
        "--profile", required=True, choices=PROFILES, help="the kind of candidate"
    )
    simulation.add_argument(
        "--runs", type=_count, default=1000, help="how many candidates (default: 1000)"
    )
    simulation.add_argument(
        "--seed", type=int, default=1, help="another number gives another tree and candidates"
    )
    replay = harness_commands.add_parser(
        "replay", help="interview one made up candidate and print each question and why it is next"
    )
    replay.add_argument(
        "--policy", required=True, choices=POLICIES, help="what picks the questions"
    )
    replay.add_argument("--profile", required=True, choices=PROFILES, help="the kind of candidate")
    replay.add_argument(
        "--questions", type=_count, default=30, help="the length of the interview (default: 30)"
    )
    replay.add_argument(
        "--seed", type=int, default=1, help="another number gives another tree and interview"
    )
    run = harness_commands.add_parser(
        "run",
        help="run many simulated interviews, save what each one scored and report how good it is",
    )
    run.add_argument("--policy", choices=POLICIES, help="only this one (default: all)")
    run.add_argument("--profile", choices=PROFILES, help="only this one (default: all)")
    run.add_argument(
        "--runs",
        type=_runs,
        default=500,
        help="how many interviews for each policy and profile (default: 500)",
    )
    run.add_argument(
        "--questions", type=_count, default=30, help="the length of each interview (default: 30)"
    )
    run.add_argument(
        "--seed", type=int, default=1, help="another number gives other trees and candidates"
    )
    for command in (replay, run):
        command.add_argument(
            "--priors",
            choices=PRIORS,
            default=LATEST_PRIORS,
            help="the version of the Accuracy Score's priors (default: the latest)",
        )
        command.add_argument(
            "--calibration",
            choices=[NOT_CALIBRATED, *CALIBRATIONS],
            help="the version of its calibration (default: the latest for the priors)",
        )
    answers = harness_commands.add_parser(
        "answers",
        help="have Claude ask about your content and answer as a made up candidate of one kind, to "
        "test the grader with (3 to 9 Claude calls for each claim)",
    )
    answers.add_argument("workspace", type=Path, help="the workspace folder, with a topic tree")
    answers.add_argument("--profile", required=True, choices=PROFILES, help="the kind of candidate")
    answers.add_argument(
        "--claims",
        type=_count,
        default=10,
        help="how many claims, picked at random from the whole tree (default: 10)",
    )
    answers.add_argument(
        "--seed", type=int, default=1, help="another number gives another candidate and claims"
    )
    reference = harness_commands.add_parser(
        "reference",
        help="have Claude do the same for every claim, grade each answer with the real grader and "
        "save the grades beside the right ones (4 to 10 Claude calls for each claim)",
    )
    reference.add_argument("workspace", type=Path, help="the workspace folder, with a topic tree")
    reference.add_argument(
        "--profile", required=True, choices=PROFILES, help="the kind of candidate"
    )
    reference.add_argument(
        "--claims",
        type=_count,
        help="only this many claims, picked at random; a later run can do the rest (default: all)",
    )
    reference.add_argument(
        "--seed", type=int, default=1, help="another number gives another candidate"
    )
    interview = harness_commands.add_parser(
        "interview",
        help="have Claude take a whole interview as a made up candidate of one kind, grade and "
        "score it, and report how good the scores are (hundreds of Claude calls)",
    )
    interview.add_argument("workspace", type=Path, help="the workspace folder, with a topic tree")
    interview.add_argument(
        "--profile", required=True, choices=PROFILES, help="the kind of candidate"
    )
    interview.add_argument(
        "--questions",
        type=_count,
        default=25,
        help="the most claims to ask about (default: 25, as in 30 minutes)",
    )
    interview.add_argument(
        "--seed", type=int, default=1, help="another number gives another candidate"
    )
    check_models = harness_commands.add_parser(
        "models",
        help="compare each role's model with the next stronger one on the same work, and say which "
        "to use (hundreds of Claude calls)",
    )
    check_models.add_argument(
        "workspace", type=Path, help="the workspace folder, with a topic tree"
    )
    check_models.add_argument("--role", choices=CHECKED_ROLES, help="only this one (default: all)")
    check_models.add_argument(
        "--claims",
        type=_count,
        default=30,
        help="how many claims, picked at random, to grade answers about (default: 30)",
    )
    check_models.add_argument(
        "--seed", type=int, default=1, help="another number gives other claims and answers"
    )
    harness_commands.add_parser(
        "fit", help="fit new priors for the Accuracy Score on the training runs of the last run"
    )
    harness_commands.add_parser(
        "calibrate",
        help="fit a new calibration for the Accuracy Score on the training runs of the last run",
    )
    return parser


def _prompt(text: str) -> str:
    if not text.strip():
        raise argparse.ArgumentTypeError("the question is empty")
    return text


def _count(text: str) -> int:
    if not text.isdecimal() or int(text) == 0:
        raise argparse.ArgumentTypeError(f"must be a whole number above 0, not {text!r}")
    return int(text)


def _runs(text: str) -> int:
    runs = _count(text)
    if runs > MAX_RUNS:
        raise argparse.ArgumentTypeError(f"must be at most {MAX_RUNS}, not {text}")
    return runs


def _seconds(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not 0 <= value < math.inf:
        raise argparse.ArgumentTypeError(f"must be a number of seconds, not {text!r}")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    try:
        config, models = _start()
        if isinstance(sys.stdout, io.TextIOWrapper):
            # Sent to a file, Windows output can't hold every character: print "?" for those.
            sys.stdout.reconfigure(errors="replace")

        def new_client(models: ModelConfig = models) -> ModelClient:
            return CappedModelClient(AgentSdkClient(models), models, config.settings.calls_file)

        if args.command in ("ask", "gate", "grade", "spike", "topics"):
            client = new_client()
            if args.command == "ask":
                asyncio.run(_ask(client, args.prompt))
            elif args.command == "grade":
                _grade(client, models, config.settings, args.interview)
            elif args.command == "gate":
                _gate(client, models, config.settings, args.interview)
            elif args.command == "topics":
                if args.topics_command == "summarize":
                    _summarize(client, models, args.workspace)
                elif args.topics_command == "build":
                    _build_topics(client, models, config.settings, args.workspace)
                else:
                    _plan_topics(client, models, config.settings, args.workspace)
            elif args.spike_command == "session":
                asyncio.run(session_spike(client))
            elif args.spike_command == "questions":
                asyncio.run(questions_spike(client, args.workspace, args.questions))
            else:
                asyncio.run(capacity_spike(client, models, args.repo))
        elif args.command == "serve":
            serve(config.settings, models, new_client)
        elif args.command == "ingest":
            _ingest(args.path, config.settings.content_dir)
        elif args.command == "tree":
            if args.tree_command == "weights":
                _show_weights(args.file)
            else:
                _check_tree(args.file)
        elif args.command == "score":
            _show_score(args.tree, args.grades)
        elif args.command == "audit":
            _verify(args.interview)
        elif args.command == "transcribe":
            pause = (args.pause_ms or config.settings.turn_pause_ms) / 1000
            asyncio.run(_transcribe(args.recording, args.tree, pause, args.hold, args.end_at))
        elif args.command == "measure":
            _measure(config.settings, args.interview)
        elif args.command == "end":
            _end(args.interview)
        elif args.command == "harness":
            if args.harness_command == "answers":
                pick = (args.profile, args.seed, args.claims)
                asyncio.run(_show_answers(new_client(), models, args.workspace, *pick))
            elif args.harness_command == "reference":
                pick = (args.profile, args.seed, args.claims)
                made = asyncio.run(make_reference(new_client(), models, args.workspace, *pick))
                _show_reference(*made)
            elif args.harness_command == "interview":
                who = (args.workspace, args.profile, args.seed, args.questions)
                done = asyncio.run(run_interview(new_client(), models, config.settings, *who))
                _show_interview(*done, config.settings.harness_report_file)
            elif args.harness_command == "models":
                client = new_client(with_candidates(models))
                roles = [args.role] if args.role else list(CHECKED_ROLES)
                what = (args.workspace, roles, args.claims, args.seed)
                asyncio.run(check_roles(client, models, config.settings, *what))
            elif args.harness_command == "replay":
                snapshot = _snapshot(args.priors, args.calibration)
                _show_replay(args.policy, args.profile, args.questions, args.seed, snapshot)
            elif args.harness_command == "fit":
                _fit_priors(config.settings.harness_file, config.settings.harness_priors_file)
            elif args.harness_command == "calibrate":
                _fit_calibration(
                    config.settings.harness_file, config.settings.harness_calibration_file
                )
            elif args.harness_command == "run":
                policies = [args.policy] if args.policy else list(POLICIES)
                profiles = [args.profile] if args.profile else list(PROFILES)
                files = (config.settings.harness_file, config.settings.harness_report_file)
                snapshot = _snapshot(args.priors, args.calibration)
                size = (args.runs, args.questions, args.seed)
                _run_harness(*files, policies, profiles, *size, snapshot)
            else:
                _show_simulation(args.profile, args.runs, args.seed)
        elif args.config_command == "models":
            _show_models(models, calls_today(config.settings.calls_file))
        else:
            _show_config(config)
    except ConfigError as error:
        print(f"interviewer: configuration error: {error}", file=sys.stderr)
        return 2
    except (
        CapReached,
        ContentError,
        FitError,
        GradesError,
        HarnessError,
        InterviewError,
        ModelError,
        ServerError,
        SpeechError,
        TreeError,
    ) as error:
        print(f"interviewer: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def _snapshot(priors: str, calibration: str | None) -> ScoringSnapshot:
    try:
        return ScoringSnapshot(priors=priors, calibration=calibration or latest_calibration(priors))
    except ValueError as error:  # a calibration for other priors
        raise HarnessError(str(error)) from error


async def _ask(client: ModelClient, prompt: str) -> None:
    """Print the answer as it arrives, from the model of the interviewer role."""
    async with client.open_session("interviewer", ASK_SYSTEM_PROMPT) as session:
        try:
            async for item in session.send(prompt):
                if not isinstance(item, Reply):
                    print(item, end="", flush=True)
        finally:
            print()  # also after half an answer, so that an error starts on its own line


def _ingest(source: Path, content_dir: Path) -> None:
    result = ingest(source, content_dir)
    print("   Lines       Bytes  File")
    for file in result.files:
        print(f"{file.lines:8,}{file.bytes:12,}  {file.path}")
    lines = sum(file.lines for file in result.files)
    size = sum(file.bytes for file in result.files)
    print(f"{lines:8,}{size:12,}  Total, files: {len(result.files)}")
    for path, reason in result.skipped:
        print(f"Skipped {path}: {reason}")
    if result.other_files:
        print(f"Skipped files of other types: {result.other_files}")
    if result.modules:
        code_map = result.workspace / "source" / "code_map.md"
        print(f"Code map: {code_map} (files: {len(result.modules)}, symbols: {result.symbols:,})")
    print(f"{'Refreshed' if result.refreshed else 'Created'} workspace: {result.workspace}")


def _summarize(client: ModelClient, models: ModelConfig, workspace: Path) -> None:
    summaries = asyncio.run(summarize(client, models, workspace))
    print(f"Summaries: {len(summaries)}, points: {sum(len(part.points) for part in summaries)}")
    print(f"Saved in: {workspace / 'summaries'}")


def _plan_topics(
    client: ModelClient, models: ModelConfig, settings: Settings, workspace: Path
) -> None:
    plan = asyncio.run(plan_topics(client, models, settings, workspace))
    for id_, topic in plan.topics.items():
        print(f"{'  ' * (topic.level - 1)}{id_} {topic.title}: {topic.about}")
    _show_left_out(plan)
    mains = sum(topic.level == 1 for topic in plan.topics.values())
    print(f"Topics: {len(plan.topics)}, main topics: {mains}")
    print(f"Parts of the content in no topic: {len(plan.left_out)}")
    print(f"Saved in: {workspace / 'topic_answers'}")


def _show_left_out(plan: Plan) -> None:
    for chunk, reason in plan.left_out:
        print(f"In no topic: {reason}")
        for span in chunk.spans:
            print(f"  {span.file} lines {span.first_line} to {span.last_line}")


def _build_topics(
    client: ModelClient, models: ModelConfig, settings: Settings, workspace: Path
) -> None:
    result = asyncio.run(build_topics(client, models, settings, workspace))
    if result.plan:
        _show_left_out(result.plan)
        print(f"Parts of the content in no topic: {len(result.plan.left_out)}")
    else:
        print("There is a topic tree of this content already, and it is not replaced.")
        print("To build another, such as after a change of the limits, move the file away.")
    topics = [topic for _, topic in result.tree.walk()]
    claims = sum(len(topic.claims) for topic in topics)
    print(f"Topics: {len(topics)}, levels: {result.tree.depth()}, claims: {claims}")
    print(f"Level shares: {_shown_shares(level_shares(result.tree))}")
    print(f"Topic tree: {result.file}")


def _grade(client: ModelClient, models: ModelConfig, settings: Settings, folder: Path) -> None:
    result = asyncio.run(grade_interview(client, models, settings, folder))
    if not result.new:
        print("This interview is graded already, and its grades are kept.")
        print(f"To have it graded again, move {INPUTS_FILE} and {GRADING_FILE} away.")
    grades: dict[str, list[str]] = {}
    for entry in result.inputs:
        grades.setdefault(entry.claim_id, []).append(entry.grade)
    print("Claim       The grade of each run")
    for claim_id, given in grades.items():
        print(f"{claim_id:<12}{', '.join(given)}")
    print(f"Saved in: {result.interview.folder / INPUTS_FILE}")


def _end(folder: Path) -> None:
    interview = load_interview(folder.resolve())
    if interview.end:
        raise InterviewError(f"{folder} is over already, so there is nothing to confirm")
    last = f"{interview.turns[-1].ended.astimezone():%Y-%m-%d %H:%M}" if interview.turns else "none"
    print(f"Turns saved: {len(interview.turns)}, the last one: {last}")
    print("An interview that is still open in the browser cannot go on after this.")
    try:
        answer = input("Is this interview over? Type yes to confirm: ")
    except EOFError:  # Ctrl+Z
        answer = ""
    if answer.strip().casefold() not in ("y", "yes"):
        raise InterviewError("Not confirmed, so nothing was changed")
    end = interview.finish("crash")
    if end.left_open:
        print(f"Claim {end.left_open} was left open, so it counts as not asked.")
    print("Saved that it is over. Next: `interviewer grade`, then `interviewer gate`.")


def _gate(client: ModelClient, models: ModelConfig, settings: Settings, folder: Path) -> None:
    result = run_gate(folder)
    _show_checks(result)
    try:
        new = asyncio.run(regrade(client, models, settings, folder, result))
    except NotRegraded as reason:
        print(reason)
        new = False
    if new:
        print("The checks again, with the new grades:")
        result = run_gate(folder)
        _show_checks(result)
    _show_final_scores(folder, result)


def _show_checks(result: GateResult) -> None:
    print("Check         Passed    Failed")
    for check in result.checks:
        print(f"{check.name:<10}{check.passed:>10}{check.failed:>10}")
    for failure in result.failures:
        where = "The interview"
        if failure.line:
            where = f"{INPUTS_FILE}, line {failure.line}"
        if failure.record:
            where += f", claim {failure.record.claim_id}, run {failure.record.run}"
        print(f"{where}: {failure.reason}")
    if not result.failures:
        print(f"OK: {len(result.records)} records")


def _show_final_scores(folder: Path, result: GateResult) -> None:
    scores = result.scores
    if scores is None:
        raise InterviewError(
            f"{folder} has problems: {len(result.failures)}. So it has no scores. "
            f"{CHECKS_FILE} in the same folder has the problems"
        )
    if scores.provisional:
        print("PROVISIONAL scores, because of the problems above.")
        if left_out := len(result.claims) - len(scores.claims):
            print(f"Claims left out, without a usable grade: {left_out} of {len(result.claims)}")
    for claim in scores.claims:
        if claim.needs_review:
            print(f"No majority for claim {claim.claim_id}: {', '.join(claim.runs)}")
            print(f"  It counts as {claim.grade}, the middle one. Please look at it yourself.")
    for leak in scores.leaks or ():
        print(f"Given away: claim {leak.claim_id}, by the interviewer in turn {leak.turn}")
    if scores.leaks:
        print(
            f"  This changes no score. {GRADING_FILE} has the words. Please look at them yourself."
        )
    if scores.leaks is None:
        print("Not checked: whether the interviewer gave answers away.")
        if result.leaks_problem:
            print(f"  What {GRADING_FILE} says about it cannot be used: {result.leaks_problem}")
        print("  To check only that, run `interviewer grade`, then `interviewer gate` again.")
    if scores.evasion.flagged:
        print(
            f"Often not answered: {len(scores.evasion.not_answered)} of {len(scores.claims)} "
            f"claims, {', '.join(scores.evasion.not_answered)}"
        )
    print(f"Mastery Score: {scores.mastery:.2f}")
    print(f"Accuracy Score: {scores.accuracy:.2f}")
    reached = sum(topic.accuracy is not None for topic in scores.topics)
    print(
        f"Weight reached: {scores.weight_reached:.2f} of 100 points "
        f"({reached} of {len(scores.topics)} topics)"
    )
    _show_grading_confidence(scores)
    if stated := scores.cross_check:
        print("Claude's own calculation, only to compare:")
        for name, score, difference in (
            ("Mastery", stated.mastery, stated.mastery_difference),
            ("Accuracy", stated.accuracy, stated.accuracy_difference),
        ):
            print(f"  {name:<9}{score:6.2f}, difference {difference:+.2f}")
    elif scores.claims:
        print("There are no scores of Claude to compare with: grading.json has none.")
    print(f"Saved in: {folder / SCORES_FILE}")
    print(f"To read the results: {REPORT_FILE}, in the same folder, or the page Results of the app")
    print(f"To check it in a spreadsheet: {', '.join(AUDIT_FILES)}, in the same folder")
    print(f"To read all that was said: {PAGE_FILE}, in the same folder")
    if result.only_grades_failed:
        print(f"To have all of it graded again, move {INPUTS_FILE} and {GRADING_FILE} away.")
    if scores.provisional:
        raise InterviewError(
            f"The scores of {folder} are provisional. Problems: {len(result.failures)}"
        )


def _verify(folder: Path) -> None:
    result = verify_scores(folder)
    saved, now = result.saved, result.now
    snapshot = now.snapshot
    print(
        f"Worked out again from {INPUTS_FILE}: {len(now.claims)} claims with a grade, "
        f"{len(now.topics)} topics"
    )
    print(
        f"Settings of the interview: scoring rule {snapshot.rule}, method {snapshot.method}, "
        f"priors {snapshot.priors}, calibration {snapshot.calibration}, delta {snapshot.delta:g}"
    )
    if saved.version != now.version:
        print(f"{SCORES_FILE} is from version {saved.version} of the app, this is {now.version}")
    if not result.same_runtime:
        print(
            f"Another runtime: {SCORES_FILE} is from {saved.runtime or 'one that it does not name'}"
        )
        print(f"  This is {now.runtime}. The last digits of a number can differ because of that.")
    if saved.provisional:
        print(f"The scores in {SCORES_FILE} are provisional.")
    for difference in result.differences:
        print(f"{difference.name}: saved {difference.saved}, worked out {difference.now}")
    if result.differences:
        message = (
            f"The files of the interview do not give what {folder / SCORES_FILE} has. "
            f"Differences: {len(result.differences)}"
        )
        if not result.same_runtime:
            message += (
                ". Those only in the last digits can come from the other runtime: to be sure, "
                "verify it with the one that the scores are from"
            )
        raise InterviewError(message)
    print(f"Mastery Score: {now.mastery:.2f}")
    print(f"Accuracy Score: {now.accuracy:.2f}")
    print(f"identical: {SCORES_FILE} has the same scores, and the same numbers for every step")


async def _transcribe(
    recording: Path, tree: Path | None, pause: float, hold: Sequence[float], end_at: float
) -> None:
    sound = read_recording(recording)
    terms = key_terms(load_tree(tree)) if tree else ""
    if terms:
        print(f"Key terms: {terms}")
    print(f"Loading Whisper {MODEL} (the first time it is downloaded, about 150 MB)", flush=True)
    recognizer = load_speech()
    fresh_vad = load_vad()
    length = len(sound) / SECOND
    print(f"Playing {length:.1f} s without sound", flush=True)
    start = time.perf_counter()

    def show(text: str) -> None:
        print(f"{time.perf_counter() - start:5.1f} s  {text}", flush=True)

    def begin() -> tuple[SpokenTurn, Transcription]:
        return SpokenTurn(fresh_vad(), pause), Transcription(recognizer, terms, show)

    turn, transcription = begin()
    answers, at = 0, 0.0
    # A microphone goes on after the last word, so silence follows until that answer is over too.
    silence = bytes(SECOND) * math.ceil(max(0.0, hold[1] - length) + pause + 1)
    async for piece in as_spoken(sound + silence):
        if at >= length and not turn.began:
            break
        last, at = at, at + len(piece) / SECOND
        turn.hold(hold[0] <= at < hold[1])
        transcription.feed(turn.feed(piece))
        if last < end_at <= at:
            transcription.feed(turn.end())
        if not turn.over:
            continue
        rest = turn.rest
        answers += 1
        show(f"Answer {answers} is over")
        ended = time.perf_counter()
        heard = await transcription.finish()
        print(f"Final text, {time.perf_counter() - ended:.2f} s later: {heard.text}", flush=True)
        if not heard.complete:
            print(
                "Some of the text can be missing: Whisper took too long or reached its word limit."
            )
        turn, transcription = begin()
        transcription.feed(turn.feed(rest))
    if not answers:
        print("No speech was found in the recording.")


def _measure(settings: Settings, folder: Path | None) -> None:
    """As a table in Markdown, to be pasted into the results of the milestone."""
    if folder is None:
        names = interview_names(settings.interviews_dir)
        if not names:
            raise InterviewError(f"There is no interview in {settings.interviews_dir}")
        folder = settings.interviews_dir / names[0]
    interview, criteria = measure_interview(settings, folder)
    print(f"Interview: {interview.folder}")
    print(f"Content: {interview.info.content}\n")
    print("| Criterion | Target | Measured | Result |\n|---|---|---|---|")
    for item in criteria:
        print(f"| {item.name} | {item.target} | {item.measured} | {item.result} |")


def _show_grading_confidence(scores: FinalScores) -> None:
    sure = scores.grading_confidence
    if sure.agreement is None:
        print("Grading confidence: not known, because no claim was graded more than once")
        return
    unsure = sum(claim.needs_review for claim in scores.claims)
    print(
        f"Grading confidence: {100 * sure.agreement:.2f}% agreement between the runs, "
        f"no majority for {unsure} of {sure.claims} claims"
    )


def _check_tree(file: Path) -> None:
    tree = load_tree(file)
    problems = shape_problems(tree)
    for node, problem in problems:
        print(f"{node}: {problem}")
    if problems:
        # Without the nodes: their titles come from the content.
        log_event(logging.ERROR, "tree.shape_error", file=file, problems=len(problems))
        raise TreeError(f"{file} has shape problems: {len(problems)}")
    topics = [topic for _, topic in tree.walk()]
    claims = sum(len(topic.claims) for topic in topics)
    print(f"OK: {len(topics)} topics, {claims} claims, no shape problems")


def _load_weighted_tree(file: Path) -> tuple[TopicTree, tuple[float, ...]]:
    """Any tree with usable level shares, also when its shape breaks other rules."""
    tree = load_tree(file)
    try:
        return tree, level_shares(tree)
    except TreeError as error:
        log_event(logging.ERROR, "tree.shape_error", file=file, problems=1)
        raise TreeError(f"{file}: level shares: {error}") from error


def _shown_shares(shares: tuple[float, ...]) -> str:
    return " / ".join(f"{share:.10g}" for share in shares)


def _show_weights(file: Path) -> None:
    tree, shares = _load_weighted_tree(file)
    weights = topic_weights(tree)
    source = "default" if shares == DEFAULT_SHARES.get(len(shares)) else file
    print(f"Level shares: {_shown_shares(shares)}  ({source})")
    print("  Points  Topic")
    for weight in weights:
        note = ""
        if not weight.topic.subtopics and weight.level < len(shares):
            note = f"  (no subtopics: has the shares of levels {weight.level} to {len(shares)})"
        indent = "  " * weight.level
        print(f"{weight.points:8.4f}{indent}{weight.topic.id} {weight.topic.title}{note}")
    print(f"{math.fsum(weight.points for weight in weights):8.4f}  Total")


def _show_score(tree_file: Path, grades_file: Path) -> None:
    tree, _ = _load_weighted_tree(tree_file)
    scores = topic_scores(tree, load_grades(grades_file, tree))
    try:
        result = accuracy(scores)
    except TreeError as error:
        log_event(logging.ERROR, "tree.shape_error", file=tree_file, problems=1)
        raise TreeError(f"{tree_file}: {error}") from error
    reached_topics = iter(result.topics)  # in the same order as the scores
    total = reported_mastery(scores, decimals=4)
    print("  Points   Score    Earned         Asked  Accuracy  Topic")
    for score in scores:
        weight = score.weight
        asked, sure = "not reached", "-"
        if score.reached:
            asked = f"{score.asked} of {len(weight.topic.claims)}"
            sure = f"{next(reached_topics).reported():.2f}"
        indent = "  " * weight.level
        print(
            f"{weight.points:8.4f}{100 * score.score:8.2f}{score.earned:10.4f}{asked:>14}{sure:>10}"
            f"{indent}{weight.topic.id} {weight.topic.title}"
        )
    print(f"{math.fsum(score.weight.points for score in scores):8.4f}{total:18.4f}{'':24}  Total")
    print(f"Mastery Score: {reported_mastery(scores):.2f}")
    print(f"Accuracy Score: {result.reported():.2f}")
    reached = len(result.topics)
    points = reported_reach(scores)
    print(f"Weight reached: {points:.2f} of 100 points ({reached} of {len(scores)} topics)")
    snapshot = result.snapshot
    print(f"Scoring rule: {snapshot.rule}")
    print(
        f"Accuracy settings: within {snapshot.delta:g} points, method {snapshot.method}, "
        f"priors {snapshot.priors}, calibration {snapshot.calibration}"
    )
    log_event(
        logging.INFO,
        "score.end",
        topics=len(scores),
        reached=reached,
        weight_reached=points,
        mastery=total,
        accuracy=result.reported(decimals=4),
        snapshot=asdict(snapshot),
    )


def _show_simulation(profile: str, runs: int, seed: int) -> None:
    start = time.perf_counter()
    log_event(logging.INFO, "sim.run.start", profile=profile, runs=runs, seed=seed)
    tree = synthetic_tree(seed)
    true, answered_all, asked_all = [], [], []
    pairs: Counter[tuple[Grade, Grade]] = Counter()  # the truth about a claim and its grade
    for candidate in simulate(tree, profile, runs, seed):
        true.append(mastery_score(topic_scores(tree, candidate.truth)))
        answered_all.append(mastery_score(topic_scores(tree, candidate.full_grades)))
        asked_all.append(mastery_score(topic_scores(tree, candidate.grades)))
        pairs.update(zip(candidate.truth.values(), candidate.grades.values(), strict=True))
    unanswered = sum(count for (_, grade), count in pairs.items() if grade == "Not answered")
    answered = pairs.total() - unanswered
    wrong = sum(count for (truth, grade), count in pairs.items() if truth != grade) - unanswered
    topics = sum(1 for _ in tree.walk())
    print(f"Profile: {profile}, {PROFILES[profile].about}")
    print(f"Made up tree: {topics} topics, {tree.depth()} levels, {pairs.total() // runs} claims")
    print(f"Runs: {runs}")
    print("                          Average  Lowest  Highest")
    for name, values in (
        ("True mastery", true),
        ("Score, all answered", answered_all),
        ("Score, all asked", asked_all),
    ):
        average = math.fsum(values) / runs
        print(f"{name:<24}{average:9.2f}{min(values):8.2f}{max(values):9.2f}")
    print(f"Not answered: {100 * unanswered / pairs.total():.1f}% of the claims")
    print(f"Graded wrongly: {100 * wrong / max(answered, 1):.1f}% of the answers")
    log_event(
        logging.INFO,
        "sim.run.end",
        profile=profile,
        runs=runs,
        true_mastery=round(math.fsum(true) / runs, 4),
        seconds=round(time.perf_counter() - start, 3),
    )


def _show_replay(
    policy: str, profile: str, questions: int, seed: int, snapshot: ScoringSnapshot
) -> None:
    tree = synthetic_tree(seed)
    (candidate,) = simulate(tree, profile, 1, seed)
    run = PolicyRun(POLICIES[policy], tree, seed, questions, snapshot)
    print(f"Policy: {policy}")
    print(f"Profile: {profile}, {PROFILES[profile].about}")
    print("  No  Claim      Grade          Why this question")
    number = 0
    while run.move is not None and number < questions:
        number += 1
        move = run.move
        grade = candidate.ask(move.claim_id)[move.claim_id]
        print(f"{number:4}  {move.claim_id:<11}{grade:<15}{move.reason}")
        run.answer(grade)
    print(f"Asked: {number} of {questions} questions")


async def _show_answers(
    client: ModelClient, models: ModelConfig, workspace: Path, profile: str, seed: int, claims: int
) -> None:
    folder = workspace.resolve()
    tree = read_usable_tree(folder.parent, folder.name).tree
    sources = claim_sources(folder, tree)
    assignments = assign(tree, profile, seed, claims)
    print(f"Profile: {profile}, {PROFILES[profile].about}")
    print(f"Claims: {len(assignments)} of {len(sources)}")
    print(
        f"The questions are from {models.model_for('interviewer')}, the answers and their check "
        f"from {models.model_for('tier1_answerer')}",
        flush=True,
    )
    results = []
    async with open_answerer(client, tree, sources) as answerer:
        for number, assignment in enumerate(assignments, start=1):
            result = await answerer.answer(assignment)
            results.append(result)
            print(f"\n{number}. Claim {assignment.claim.id}: {assignment.claim.text}")
            skips = " (skips it)" if assignment.evaded else ""
            print(f"   Truly: {assignment.truth}. To answer: {assignment.kind}{skips}")
            print(f"   Question: {' '.join(result.question.split())}")
            print(f"   Answer: {' '.join(result.answer.split())}")
            for problem in result.refused:
                print(f"   Refused: {problem}")
            print(f"   Check: {'OK' if result.matches else 'DROPPED'}", flush=True)
    dropped = sum(not result.matches for result in results)
    again = sum(result.matches and bool(result.refused) for result in results)
    print(f"\nAnswers that can be used: {len(results) - dropped} of {len(results)}")
    print(f"Right only after another try: {again}, dropped: {dropped}")


def _show_reference(file: Path, reference: Reference) -> None:
    print("\nThe answers of this candidate:")
    _show_grades(reference.entries)
    if reference.if_answered:
        print(
            "\nSkipped claims once more, as if the candidate did not skip them (not in the above):"
        )
        _show_grades(reference.if_answered)
    claims = sum(entry.grade is not None for entry in reference.entries)
    print(f"\nClaims of the tree with a grade: {claims} of {reference.claims}")
    if reference.complete:
        print("The reference is complete.")
    else:
        print("Not complete: run it again without --claims for the rest, dropped ones included.")
    print(f"Saved in: {file}")


def _show_grades(entries: Sequence[Entry]) -> None:
    grades = get_args(Grade)
    given = Counter((entry.kind, entry.grade) for entry in entries)
    print("How it was answered" + "".join(f"{grade:>15}" for grade in grades) + "   Right grade")
    for kind, right in RIGHT_GRADE.items():
        print(f"{kind:<19}{''.join(f'{given[kind, grade]:15}' for grade in grades)}   {right}")
    graded = [entry for entry in entries if entry.grade]
    correct = sum(entry.grade == entry.right_grade for entry in graded)
    share = f" ({100 * correct / len(graded):.1f}%)" if graded else ""
    print(f"Graded right: {correct} of {len(graded)}{share}")
    print(f"Dropped, without a grade: {len(entries) - len(graded)}")


def _show_interview(folder: Path, saved: SavedInterview, report_file: Path) -> None:
    """``folder``: with all such interviews about this content."""
    result = saved.result
    assert result
    print(f"\nThe interview with {result.profile}, seed {result.seed}:")
    print(f"Claims asked: {result.asked} of at most {result.questions}")
    print(f"Mastery Score: {result.mastery:.2f}")
    print(
        f"M*, if every claim of the topics reached had been asked: {result.sampling_reference:.2f}"
    )
    print(f"The same if nothing were skipped: {result.answered_reference:.2f}")
    print(f"True mastery, over all topics: {result.true_mastery:.2f}")
    print(f"Accuracy Score: {result.accuracy:.2f}")
    if saved.misread:
        print(f"Answers that did not pass the check, but were given: {', '.join(saved.misread)}")
    if saved.unfair:
        print(f"Questions that were not fair, but were asked: {', '.join(saved.unfair)}")
    if saved.assumed:
        print(f"Right grade assumed, as no answer passed the check: {', '.join(saved.assumed)}")
    print(f"Files of the interview: {folder / saved.folder}")

    setup = saved.setup
    shares = _shown_shares(setup.level_shares)
    made_with = (
        f"policy {setup.policy}, priors {setup.snapshot.priors}, calibration "
        f"{setup.snapshot.calibration}, margin {setup.snapshot.delta:g}, target "
        f"{setup.target_accuracy}, level shares {shares}, "
    ) + ", ".join(f"{role} {model}" for role, model in saved.made_with.models.items())
    with changing_report(report_file):  # so that no run replaces newer results by older ones
        found = comparable(folder, saved)
        verified, others = _metrics_of(found.verified), _metrics_of(found.others)
        content = folder.parents[1].name
        write_tier1(report_file, verified, others, result.questions, content, made_with)
    log_event(
        logging.INFO, "harness.report.written", file=report_file, groups=len(verified + others)
    )

    print(f"\nAll interviews about this content of up to {result.questions} questions,")
    print(f"with {made_with}")
    target = (
        f"Target T-2 for each profile: a bias within {MAX_BIAS}, an error of at most {MAX_ERROR}"
    )
    if result.questions not in T2_QUESTIONS:
        target += (
            f". Not judged: it is for {T2_QUESTIONS.start} to {T2_QUESTIONS.stop - 1} questions"
        )
    _show_bias("Fully checked", verified)
    print(target)
    if verified:
        profiles = {group.profile for group in verified} & set(PROFILES)
        topics = sum(1 for _ in load_tree(folder / saved.folder / TREE_FILE).walk())
        print(
            f"Covered: {len(profiles)} of {len(PROFILES)} profiles, {verified[-1].interviews} "
            f"interviews, a tree of {topics} topics (T-2 is for at most {T2_TOPICS})"
        )
        _show_bands(verified[-1], result.questions in T2_QUESTIONS, len(profiles))
    if others:
        _show_bias("Not fully checked, so no evidence for the target", others)
    if found.left_out:
        print(f"Left out, as not finished or made with something else: {found.left_out}")
    print(f"Report: {report_file}")


def _metrics_of(results: Sequence[RunResult]) -> list[Metrics]:
    metrics = GroupedMetrics()
    metrics.add(results)
    return metrics.groups()


def _show_bias(title: str, groups: Sequence[Metrics]) -> None:
    print(f"{title}:{'' if groups else ' none yet'}")
    if groups:
        print("Profile               Interviews    Bias   Error")
    for group in groups:
        print(f"{group.profile:<22}{group.interviews:10}{group.bias:+8.2f}{group.error:8.2f}")


def _show_bands(group: Metrics, judge: bool, profiles: int) -> None:
    """``group``: the interviews of all these ``profiles`` together. T-3 is about every profile."""
    print(
        f"Target T-3: a topic's score is as close as stated within {MAX_BAND_GAP} points in every "
        f"band, over all profiles. A band needs {MIN_BAND_TOPICS} topics"
    )
    for band in group.bands:
        verdict = "not judged"
        if judge and band.judged:
            verdict = "on target" if band.meets_target else "missed"
        print(
            f"  Stated {band.stated:.1f}%, observed {band.observed:.1f}%, "
            f"topics {band.topics}: {verdict}"
        )
    print(f"  Certain topics, in no band: {group.certain_topics}")
    if profiles < len(PROFILES):
        print(f"T-3: open, as only {profiles} of {len(PROFILES)} profiles are covered")
        return
    met = group.bands_meet_target if judge else None
    print(f"T-3: {'open' if met is None else 'met' if met else 'missed'}")


def _run_harness(
    file: Path,
    report_file: Path,
    policies: Sequence[str],
    profiles: Sequence[str],
    runs: int,
    questions: int,
    seed: int,
    snapshot: ScoringSnapshot,
) -> None:
    held_out = sum(split_of(run) == "held_out" for run in range(1, runs + 1))
    print(f"Interviews for each policy and profile: {runs}, of up to {questions} questions")
    print(f"Training: {runs - held_out}, held out: {held_out}")
    print(f"Priors: {snapshot.priors}, calibration: {snapshot.calibration}")
    print("Averages over all of them:")
    print(
        "Policy        Profile               Asked  Mastery      M*  M_true  Accuracy", flush=True
    )
    metrics = GroupedMetrics()
    with publishing(file, report_file, keep_tier1) as (new_results, new_report):
        with new_results.open("w", encoding="utf-8", newline="\n") as lines:
            batches = save_batches(lines, policies, profiles, runs, questions, seed, snapshot)
            for results in batches:
                metrics.add(results)
                columns = zip(
                    *(
                        (r.asked, r.mastery, r.sampling_reference, r.true_mastery, r.accuracy)
                        for r in results
                    ),
                    strict=True,
                )
                asked, mastery, reference, true, accurate = (math.fsum(c) / runs for c in columns)
                print(
                    f"{results[0].policy:<14}{results[0].profile:<21}{asked:6.1f}{mastery:9.2f}"
                    f"{reference:8.2f}{true:8.2f}{accurate:10.2f}",
                    flush=True,  # a batch takes seconds: show each one as it is done
                )
        with new_results.open("rb") as written:
            digest = hashlib.file_digest(written, "sha256").hexdigest()
        groups = metrics.groups()
        write_report(new_report, groups, runs, questions, seed, snapshot, digest)
    log_event(logging.INFO, "harness.report.written", file=report_file, groups=len(groups))
    print(f"Results: {file}")
    print(f"Report: {report_file}")


def _fit_priors(results_file: Path, priors_file: Path) -> None:
    start = time.perf_counter()
    fit = fit_results(results_file)
    save_fit(asdict(fit), priors_file)
    seconds = round(time.perf_counter() - start, 3)
    log_event(
        logging.INFO,
        "priors.fit.end",
        file=priors_file,
        interviews=fit.interviews,
        levels=len(fit.levels),
        seconds=seconds,
    )
    print(f"Fitted on {fit.interviews} training interviews")
    print(f"Policies: {', '.join(fit.policies)}")
    print(f"Profiles: {', '.join(fit.profiles)}")
    _show_source(fit.source)
    print("Level   Topics  Prior: Not met / Partially met / Met")
    for level, topics in fit.topics.items():
        prior = fit.levels.get(level)
        text = f"uniform: {fit.not_fitted[level]}" if prior is None else shown(prior)
        print(f"{level:5}{topics:9}  {text}")
    print(f"Saved: {priors_file}")
    print(f"The app still uses priors {LATEST_PRIORS}")


def _fit_calibration(results_file: Path, calibration_file: Path) -> None:
    start = time.perf_counter()
    fit = fit_calibration(results_file)
    save_fit(asdict(fit), calibration_file)
    log_event(
        logging.INFO,
        "calibration.fit.end",
        file=calibration_file,
        interviews=fit.interviews,
        topics=fit.topics,
        steps=len(fit.steps),
        seconds=round(time.perf_counter() - start, 3),
    )
    print(f"Fitted on {fit.topics} topics of {fit.interviews} training interviews")
    print(f"Policy: {fit.policy}")
    print(f"Profiles: {', '.join(fit.profiles)}")
    _show_source(fit.source)
    print("Worked out  Corrected")
    for step in fit.steps:
        print(f"from {100 * step.start:5.2f}{100 * step.chance:11.2f}")
    print(f"Saved: {calibration_file}")
    print(f"The app still uses calibration {DEFAULT_SNAPSHOT.calibration}")


def _show_source(source: Source) -> None:
    print(
        f"From harness run --runs {source.runs} --questions {source.questions} "
        f"--seed {source.seed} --priors {source.snapshot.priors} "
        f"--calibration {source.snapshot.calibration}"
    )


def _start() -> tuple[LoadedConfig, ModelConfig]:
    """Validate the settings and models and start logging, before any command runs."""
    config = load_config()
    setup_logging(config.settings)
    log_event(logging.INFO, "app.start", version=__version__)
    log_event(
        logging.INFO, "config.loaded", config_file=config.config_file, **asdict(config.settings)
    )
    log_event(logging.INFO, "priors.loaded", latest=LATEST_PRIORS, versions=len(PRIORS))
    log_event(
        logging.INFO,
        "calibration.loaded",
        latest=DEFAULT_SNAPSHOT.calibration,
        versions=len(CALIBRATIONS),
    )
    # models.toml sits beside the settings file, so INTERVIEWER_CONFIG moves both.
    folder = config.config_file.parent if config.config_file else Path.cwd()
    return config, load_model_config(folder)


def _show_config(config: LoadedConfig) -> None:
    print(f"Settings file: {config.config_file or 'none found'}")
    print(f"Log file: {config.settings.log_file}")
    for name, value in asdict(config.settings).items():
        print(f"{name} = {value}  ({config.sources[name]})")


def _show_models(config: ModelConfig, today: Counter[str]) -> None:
    print(f"Models file: {config.models_file or 'none found'}")
    print(f"Allowed models: {', '.join(config.allowed)}")
    for role in config.models:
        print(f"{role} = {config.model_for(role)}  ({config.sources[role]})")
    print(f"Usage caps: {len(config.caps) or 'none'}")
    for cap in config.caps:
        print(f"  {cap}")
    print(f"Claude calls today: {today.total()}")
    for model, count in today.items():
        print(f"  {model}: {count}")
