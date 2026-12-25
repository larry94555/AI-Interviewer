"""Command line entry point for ``interviewer``."""

import argparse
import asyncio
import io
import logging
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from interviewer import __version__
from interviewer.agent_sdk import AgentSdkClient
from interviewer.capacity import ContentError, capacity_spike
from interviewer.config import ConfigError, LoadedConfig, load_config
from interviewer.logs import log_event, setup_logging
from interviewer.model import ModelClient, ModelError, Reply
from interviewer.model_config import ModelConfig, load_model_config
from interviewer.spike import session_spike
from interviewer.tree import TreeError, load_tree, shape_problems
from interviewer.usage import CappedModelClient, CapReached, calls_today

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
    tree = commands.add_parser("tree", help="look at a topic tree")
    tree_commands = tree.add_subparsers(dest="tree_command", required=True)
    check = tree_commands.add_parser("check", help="report what is wrong with the tree's shape")
    check.add_argument("file", type=Path, help="the topics.json file")
    return parser


def _prompt(text: str) -> str:
    if not text.strip():
        raise argparse.ArgumentTypeError("the question is empty")
    return text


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
        if args.command in ("ask", "spike"):
            client = CappedModelClient(AgentSdkClient(models), models, config.settings.calls_file)
            if args.command == "ask":
                asyncio.run(_ask(client, args.prompt))
            elif args.spike_command == "session":
                asyncio.run(session_spike(client))
            else:
                asyncio.run(capacity_spike(client, models, args.repo))
        elif args.command == "tree":
            _check_tree(args.file)
        elif args.config_command == "models":
            _show_models(models, calls_today(config.settings.calls_file))
        else:
            _show_config(config)
    except ConfigError as error:
        print(f"interviewer: configuration error: {error}", file=sys.stderr)
        return 2
    except (CapReached, ContentError, ModelError, TreeError) as error:
        print(f"interviewer: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


async def _ask(client: ModelClient, prompt: str) -> None:
    """Print the answer as it arrives, from the model of the interviewer role."""
    async with client.open_session("interviewer", ASK_SYSTEM_PROMPT) as session:
        try:
            async for item in session.send(prompt):
                if not isinstance(item, Reply):
                    print(item, end="", flush=True)
        finally:
            print()  # also after half an answer, so that an error starts on its own line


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


def _start() -> tuple[LoadedConfig, ModelConfig]:
    """Validate the settings and models and start logging, before any command runs."""
    config = load_config()
    setup_logging(config.settings)
    log_event(logging.INFO, "app.start", version=__version__)
    log_event(
        logging.INFO, "config.loaded", config_file=config.config_file, **asdict(config.settings)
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
