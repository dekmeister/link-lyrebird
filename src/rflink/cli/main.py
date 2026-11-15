"""Top-level ``rflink`` command."""

import argparse
from collections.abc import Sequence

from rflink import __version__


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for the ``rflink`` command."""
    parser = argparse.ArgumentParser(
        prog="rflink",
        description="Compute and replay time-varying RF link performance.",
    )
    parser.add_argument("--version", action="version", version=f"rflink {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``rflink`` command and return the process exit code.

    ``argv`` excludes the program name; ``None`` reads ``sys.argv``.
    """
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0
