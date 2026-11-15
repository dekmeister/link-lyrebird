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
from typing import TYPE_CHECKING

from rflink import __version__

if TYPE_CHECKING:
    from rflink.units import FloatArray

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

    summary = commands.add_parser(
        "log-summary",
        help="read one platform's log and summarise it",
        description="Read a platform's log through its adapter, as a run would, and print "
        "what was read: file hash, samples, time span on the internal timeline, sample "
        "intervals and the conversions applied. The log file is not modified.",
    )
    summary.add_argument("scenario", type=Path, help="scenario file (YAML)")
    summary.add_argument("platform", help="platform id")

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
    position.add_argument(
        "--attitude-ypr",
        default=None,
        help="platform yaw, pitch, roll (3-2-1), e.g. --attitude-ypr=90deg,0deg,30deg",
    )
    position.add_argument(
        "--lever-arm",
        default=None,
        help="antenna offset in body axes (x fwd, y right, z down), e.g. --lever-arm=0m,0m,-12m; "
        "needs --attitude-ypr",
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


def _three(text: str, dimension: object, what: str) -> tuple[float, float, float]:
    from rflink.units import Dimension, parse_quantity

    assert isinstance(dimension, Dimension)
    parts = text.split(",")
    if len(parts) != 3:
        raise ValueError(f"{what} needs three comma-separated values, got {text!r}")
    a, b, c = (parse_quantity(part, dimension) for part in parts)
    return a, b, c


def _antenna_offset(args: argparse.Namespace, ecef: "FloatArray") -> dict[str, object] | None:
    """Antenna phase centre for --attitude-ypr and --lever-arm (design doc 4.5)."""
    from rflink.geometry.antenna_frame import antenna_position_ecef
    from rflink.geometry.attitude import Attitude
    from rflink.geometry.frames import ecef_to_geodetic
    from rflink.units import Dimension

    if args.lever_arm is None and args.attitude_ypr is None:
        return None
    if args.lever_arm is None or args.attitude_ypr is None:
        raise ValueError("--lever-arm and --attitude-ypr are used together")
    yaw, pitch, roll = _three(args.attitude_ypr, Dimension.ANGLE, "--attitude-ypr")
    lever = _three(args.lever_arm, Dimension.LENGTH, "--lever-arm")
    attitude = Attitude.from_euler_ypr(yaw, pitch, roll)
    antenna = antenna_position_ecef(ecef, attitude, lever)
    lat, lon, h = ecef_to_geodetic(antenna)
    return {
        "attitude_quaternion_xyzw": [float(v) for v in attitude.quaternion_xyzw()],
        "ecef_m": [float(v) for v in antenna],
        "wgs84": {
            "lat_deg": math.degrees(float(lat)),
            "lon_deg": math.degrees(float(lon)),
            "ellipsoidal_height_m": float(h),
        },
    }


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
    try:
        antenna = _antenna_offset(args, ecef)
    except (UnitError, ValueError) as exc:
        print(f"cannot convert position: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    result: dict[str, object] = {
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
    if antenna is not None:
        result["antenna"] = antenna
    print(json.dumps(result, indent=2, sort_keys=True))
    return EXIT_OK


def _log_summary(scenario_path: Path, platform_id: str) -> int:
    import numpy as np

    from rflink.ingest import IngestError, ingest_platform
    from rflink.scenario import ScenarioError, load_scenario

    try:
        scenario = load_scenario(scenario_path)
        trajectory = ingest_platform(scenario, platform_id)
    except ScenarioError as exc:
        print(f"invalid scenario ({type(exc).__name__}):", file=sys.stderr)
        for issue in exc.issues:
            print(f"  {issue.format(exc.source)}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    except IngestError as exc:
        print(f"cannot read log: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    t = trajectory.time_s
    intervals = np.diff(t)
    attitude = trajectory.attitude_xyzw
    result = {
        "platform": trajectory.platform_id,
        "source": {
            "path": str(trajectory.source.path),
            "sha256": trajectory.source.sha256,
            "size_bytes": trajectory.source.size_bytes,
        },
        "samples": len(trajectory),
        "samples_with_position": int((~np.isnan(trajectory.ecef_m).any(axis=1)).sum()),
        "samples_with_attitude": (
            None if attitude is None else int((~np.isnan(attitude).any(axis=1)).sum())
        ),
        "first_time_s": float(t[0]),
        "last_time_s": float(t[-1]),
        "median_interval_s": float(np.median(intervals)) if intervals.size else None,
        "largest_interval_s": float(intervals.max()) if intervals.size else None,
        "provenance": trajectory.provenance,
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
    if args.command == "log-summary":
        return _log_summary(args.scenario, args.platform)
    parser.print_help()
    return EXIT_OK
