"""Command line entry point for ``interviewer``."""

import argparse
import logging
import sys
from collections.abc import Sequence
from dataclasses import asdict

from interviewer import __version__
from interviewer.config import ConfigError, LoadedConfig, load_config
from interviewer.logs import log_event, setup_logging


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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    try:
        config = _start()
    except ConfigError as error:
        print(f"interviewer: configuration error: {error}", file=sys.stderr)
        return 2
    _show_config(config)  # `config show` is the only command so far
    return 0


def _start() -> LoadedConfig:
    """Validate the settings and start logging, before any command runs."""
    config = load_config()
    setup_logging(config.settings)
    log_event(logging.INFO, "app.start", version=__version__)
    log_event(
        logging.INFO, "config.loaded", config_file=config.config_file, **asdict(config.settings)
    )
    return config


def _show_config(config: LoadedConfig) -> None:
    print(f"Settings file: {config.config_file or 'none found, using defaults'}")
    print(f"Log file: {config.settings.log_file}")
    for name, value in asdict(config.settings).items():
        print(f"{name} = {value}  ({config.sources[name]})")
