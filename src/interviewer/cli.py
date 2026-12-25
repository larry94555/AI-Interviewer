"""Command line entry point for ``interviewer``."""

import argparse
import logging
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from interviewer import __version__
from interviewer.config import ConfigError, LoadedConfig, load_config
from interviewer.logs import log_event, setup_logging
from interviewer.model_config import ModelConfig, load_model_config
from interviewer.usage import calls_today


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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    try:
        config, models = _start()
        if args.config_command == "models":
            _show_models(models, calls_today(config.settings.calls_file))
        else:
            _show_config(config)
    except ConfigError as error:
        print(f"interviewer: configuration error: {error}", file=sys.stderr)
        return 2
    return 0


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
