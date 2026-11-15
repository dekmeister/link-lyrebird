"""Top-level ``rflink`` command.

Exit codes: 0 success; 1 the input was rejected (for example an invalid
scenario); 2 the command line itself was wrong (argparse).
"""

import argparse
import json
import math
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

    position = commands.add_parser(
        "position",
        help="convert one position to WGS 84 and ECEF",
        description="Convert a position in a declared CRS and height datum to the internal "
        "frame: WGS 84 latitude, longitude and ellipsoidal height, and ECEF. Quantities "
        "need units; write negative values as --lat=-30deg so they are not read as options.",
    )
    position.add_argument("--lat", required=True, help="latitude, e.g. --lat=-30.5deg")
    position.add_argument("--lon", required=True, help="longitude, e.g. --lon=140deg")
    position.add_argument("--height", required=True, help="height, e.g. --height=215m")
    position.add_argument(
        "--height-datum",
        required=True,
        help="WGS84_ellipsoid, ellipsoidal, or an orthometric datum name with --geoid-grid",
    )
    position.add_argument("--crs", default=None, help="horizontal CRS (default EPSG:4326)")
    position.add_argument(
        "--geoid-grid", type=Path, default=None, help="geoid grid for an orthometric datum"
    )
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


def _position(args: argparse.Namespace) -> int:
    from rflink.geometry.datum import DEFAULT_CRS, DatumError, position_converter
    from rflink.geometry.frames import geodetic_to_ecef
    from rflink.units import Dimension, UnitError, parse_quantity

    try:
        lat = parse_quantity(args.lat, Dimension.ANGLE)
        lon = parse_quantity(args.lon, Dimension.ANGLE)
        height = parse_quantity(args.height, Dimension.LENGTH)
        crs = args.crs or DEFAULT_CRS
        grids = {args.height_datum: args.geoid_grid.resolve()} if args.geoid_grid else {}
        converter = position_converter(crs, args.height_datum, grids)
        lat_out, lon_out, h_out = converter.convert(lat, lon, height)
    except (UnitError, DatumError) as exc:
        print(f"cannot convert position: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    ecef = geodetic_to_ecef(lat_out, lon_out, h_out)
    result = {
        "input": {
            "crs": crs,
            "height_datum": args.height_datum,
            "lat": args.lat,
            "lon": args.lon,
            "height": args.height,
        },
        "conversion": converter.describe(),
        "wgs84": {
            "lat_deg": math.degrees(float(lat_out)),
            "lon_deg": math.degrees(float(lon_out)),
            "ellipsoidal_height_m": float(h_out),
        },
        "ecef_m": [float(v) for v in ecef],
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``rflink`` command and return the process exit code.

    ``argv`` excludes the program name; ``None`` reads ``sys.argv``.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "validate":
        return _validate(args.scenario)
    if args.command == "position":
        return _position(args)
    parser.print_help()
    return EXIT_OK
