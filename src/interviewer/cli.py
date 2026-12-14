"""Command line entry point for ``interviewer``."""

import argparse
from collections.abc import Sequence

from interviewer import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="interviewer",
        description="AI Interviewer: scores how well you understand a body of content.",
    )
    parser.add_argument("--version", action="version", version=f"interviewer {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0
