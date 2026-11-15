"""Top-level ``rflink`` command.

Exit codes: 0 success; 1 the input was rejected (for example an invalid
scenario); 2 the command line itself was wrong (argparse).
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from rflink import __version__

EXIT_OK = 0
EXIT_INVALID_INPUT = 1


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for the ``rflink`` command."""
    parser = argparse.ArgumentParser(
        prog="rflink",
        description="Compute and replay time-varying RF link performance.",
    )
    parser.add_argument("--version", action="version", version=f"rflink {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    validate = commands.add_parser(
        "validate",
        help="check a scenario file against the schema",
        description="Check a scenario file: YAML syntax, schema, units, identifiers and "
        "references. Data files named in the scenario are not opened.",
    )
    validate.add_argument("scenario", type=Path, help="scenario file (YAML)")
    return parser


def _validate(scenario_path: Path) -> int:
    from rflink.scenario import ScenarioError, load_scenario

    try:
        scenario = load_scenario(scenario_path)
    except ScenarioError as exc:
        kind = type(exc).__name__
        print(f"invalid scenario ({kind}):", file=sys.stderr)
        for issue in exc.issues:
            print(f"  {issue.format(exc.source)}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    doc = scenario.document
    antennas = sum(len(p.antennas) for p in doc.platforms)
    print(
        f"valid: {scenario.source}: scenario {doc.scenario.name!r}, "
        f"{len(doc.platforms)} platform(s), {antennas} antenna(s), {len(doc.links)} link(s)"
    )
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``rflink`` command and return the process exit code.

    ``argv`` excludes the program name; ``None`` reads ``sys.argv``.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "validate":
        return _validate(args.scenario)
    parser.print_help()
    return EXIT_OK
