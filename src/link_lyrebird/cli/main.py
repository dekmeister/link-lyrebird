"""Top-level ``lyrebird`` command.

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

from link_lyrebird import __version__
from link_lyrebird.cli.export import add_export_parser, run_export

if TYPE_CHECKING:
    from link_lyrebird.units import FloatArray

EXIT_OK = 0
EXIT_INVALID_INPUT = 1


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for the ``lyrebird`` command."""
    parser = argparse.ArgumentParser(
        prog="lyrebird",
        description="Compute and replay time-varying RF link performance.",
    )
    parser.add_argument("--version", action="version", version=f"lyrebird {__version__}")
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

    profile = commands.add_parser(
        "profile",
        help="read the scenario's DEM and buildings and print a path profile",
        description="Open the scenario's DEM and building file (environment.dem and "
        "environment.buildings) and print the raw profile between two WGS 84 ground points, "
        "as a run would build it: geodesic distance, position, terrain and surface height "
        "above the WGS 84 ellipsoid, and which points a building sets (design doc 7.2, 7.4). "
        "No file is modified.",
    )
    profile.add_argument("scenario", type=Path, help="scenario file (YAML)")
    profile.add_argument("--from-lat", required=True, help="start latitude, e.g. -30deg")
    profile.add_argument("--from-lon", required=True, help="start longitude, e.g. 140deg")
    profile.add_argument("--to-lat", required=True, help="end latitude")
    profile.add_argument("--to-lon", required=True, help="end longitude")
    profile.add_argument(
        "--msl-datum",
        help="also give heights above mean sea level in this datum (named in "
        "environment.geoid_grids)",
    )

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
    pattern = commands.add_parser(
        "pattern",
        help="read an antenna pattern file and look up its gain",
        description="Read a pattern file (link-lyrebird grid-3d or two-cut CSV) as a run would, "
        "print its metadata, and look up the gain at the given pattern angles (theta from the "
        "antenna's +z axis, phi from +x toward +y). The file is not modified.",
    )
    pattern.add_argument("file", type=Path, help="pattern file")
    pattern.add_argument("--theta", action="append", default=[], help="e.g. --theta=60deg")
    pattern.add_argument("--phi", action="append", default=[], help="e.g. --phi=45deg")
    pattern.add_argument(
        "--frequency", default=None, help="link frequency for the band check, e.g. 1.35GHz"
    )
    run = commands.add_parser(
        "run",
        help="compute a run and write its run folder",
        description="Compute every link of a scenario and write a run folder holding "
        "results.parquet and manifest.json. The default folder is runs/<run id> next to the "
        "scenario. An existing folder is never overwritten.",
    )
    run.add_argument("scenario", type=Path, help="scenario file (YAML)")
    run.add_argument("--out", type=Path, default=None, help="run folder to create")
    run.add_argument(
        "--jobs",
        type=int,
        default=None,
        help="processes to use (default: one per logical processor, or 1 for a small run with "
        "no slow model such as P.528 or ITM); the results do not depend on it, but each "
        "process takes memory",
    )

    tiles = commands.add_parser(
        "tiles",
        help="make viewer tiles from the scenario's DEM and imagery",
        description="Convert environment.dem to terrain and coverage tiles and "
        "environment.imagery to image tiles, for display only. No input file is modified and an "
        "existing folder is never overwritten.",
    )
    tiles.add_argument("scenario", type=Path, help="scenario file (YAML)")
    tiles.add_argument("--out", type=Path, required=True, help="tile folder to create")
    tiles.add_argument(
        "--max-zoom", type=int, default=None, help="finest level (default: that of the files)"
    )

    serve = commands.add_parser(
        "serve",
        help="serve a stored run to a browser on this machine",
        description="Serve a run folder, its tiles and the viewer at 127.0.0.1 only, until "
        "stopped with Ctrl+C. Nothing is computed and no file is written.",
    )
    serve.add_argument("run", type=Path, help="run folder")
    serve.add_argument("--tiles", type=Path, default=None, help="folder made by lyrebird tiles")
    serve.add_argument("--port", type=int, default=0, help="port (default: a free one)")

    view = commands.add_parser(
        "view",
        help="open a stored run in the viewer",
        description="Open the viewer on a run folder. Without one, a start page lists the runs "
        "in ./runs; so does lyrebird with no arguments. Nothing is computed. The viewer's own "
        "settings are kept in a file of the user's.",
    )
    view.add_argument("run", type=Path, nargs="?", default=None, help="run folder")
    view.add_argument("--tiles", type=Path, default=None, help="folder made by lyrebird tiles")
    view.add_argument(
        "--browser", action="store_true", help="use the default browser, not a window"
    )
    view.add_argument("--port", type=int, default=0, help="port (default: a free one)")

    add_export_parser(commands)
    return parser


def _run(scenario_path: Path, out: Path | None, jobs: int | None) -> int:
    import os

    from link_lyrebird.execution import MAX_JOBS
    from link_lyrebird.pipeline import RunError, compute_run
    from link_lyrebird.results import RunFolderError, write_run
    from link_lyrebird.scenario import ScenarioError, load_scenario

    if jobs is not None and not 1 <= jobs <= MAX_JOBS:
        print(f"cannot run: --jobs must be 1 to {MAX_JOBS}, got {jobs}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    output = None
    try:
        scenario = load_scenario(scenario_path)
        # Beside the run folder: profiles can be large, and the file is moved, not copied.
        parent = out.parent if out is not None else scenario.source.parent / "runs"
        spool = parent / f".lyrebird-profiles-{os.getpid()}.tmp"
        output = compute_run(scenario, jobs=jobs, profile_spool=spool)
        folder = out if out is not None else scenario.source.parent / "runs" / output.run_id
        manifest = write_run(
            folder,
            output.table,
            output.manifest,
            tracks=output.tracks,
            measured=output.measured,
            profiles=output.profiles,
            patterns=output.patterns,
            buildings=output.buildings,
        )
    except ScenarioError as exc:
        print(f"invalid scenario ({type(exc).__name__}):", file=sys.stderr)
        for issue in exc.issues:
            print(f"  {issue.format(exc.source)}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    except (RunError, RunFolderError) as exc:
        print(f"cannot run: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    finally:
        if output is not None and output.profiles is not None:
            output.profiles.discard()  # does nothing once write_run has moved the file
    print(
        json.dumps(
            {
                "run_id": output.run_id,
                "folder": str(manifest.parent),
                "rows": output.table.rows,
                "links": [link.id for link in scenario.document.links],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return EXIT_OK


def _tiles(args: argparse.Namespace) -> int:
    from link_lyrebird.scenario import ScenarioError, load_scenario
    from link_lyrebird.tiles import TilesError, build_tiles

    try:
        record = build_tiles(load_scenario(args.scenario), args.out, args.max_zoom)
    except ScenarioError as exc:
        print(f"invalid scenario ({type(exc).__name__}):", file=sys.stderr)
        for issue in exc.issues:
            print(f"  {issue.format(exc.source)}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    except TilesError as exc:
        print(f"cannot make tiles: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    print(json.dumps({"folder": str(args.out), **record}, indent=2, sort_keys=True))
    return EXIT_OK


def _serve(args: argparse.Namespace) -> int:
    from link_lyrebird.cli.view import make_server
    from link_lyrebird.resources import ResourceError
    from link_lyrebird.results import RunFolderError
    from link_lyrebird.server import ServerError

    try:
        server = make_server(args.run, args.tiles, args.port)
    except (ServerError, RunFolderError, ResourceError) as exc:
        print(f"cannot serve: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    with server:
        print(f"serving {args.run} at {server.url} (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("stopped", flush=True)
    return EXIT_OK


def _pattern(args: argparse.Namespace) -> int:
    from link_lyrebird.antenna import PatternError
    from link_lyrebird.ingest.patterns import read_pattern_file
    from link_lyrebird.units import Dimension, UnitError, parse_quantity

    try:
        if len(args.theta) != len(args.phi):
            raise ValueError("give --theta and --phi the same number of times")
        theta = [parse_quantity(v, Dimension.ANGLE) for v in args.theta]
        phi = [parse_quantity(v, Dimension.ANGLE) for v in args.phi]
        frequency = (
            None if args.frequency is None else parse_quantity(args.frequency, Dimension.FREQUENCY)
        )
        grid = read_pattern_file(args.file)
        gains = [float(g) for g in grid.gain_dbi(theta, phi)] if theta else []
    except (UnitError, ValueError) as exc:
        # PatternError is a ValueError.
        kind = "pattern" if isinstance(exc, PatternError) else "argument"
        print(f"cannot read {kind}: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    info = grid.info
    result: dict[str, object] = {
        "file": str(args.file),
        "sha256": info.sha256,
        "quantity": info.quantity.value,
        "provenance": info.provenance.value,
        "frequency_hz": info.frequency_hz,
        "band_hz": None if info.band is None else [info.band.low_hz, info.band.high_hz],
        "approximation": info.approximation,
        "grid": {
            "theta_points": int(grid.theta_rad.size),
            "phi_points": int(grid.phi_rad.size),
            "coarse": grid.coarse,
        },
        "lookups": [
            {"theta_deg": math.degrees(t), "phi_deg": math.degrees(p), "gain_dbi": g}
            for t, p, g in zip(theta, phi, gains, strict=True)
        ],
    }
    if frequency is not None:
        result["flags"] = sorted(flag.value for flag in grid.flags(frequency))
    print(json.dumps(result, indent=2, sort_keys=True))
    return EXIT_OK


def _validate(scenario_path: Path) -> int:
    from link_lyrebird.scenario import ScenarioError, load_scenario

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
    from link_lyrebird.units import Dimension, parse_quantity

    assert isinstance(dimension, Dimension)
    parts = text.split(",")
    if len(parts) != 3:
        raise ValueError(f"{what} needs three comma-separated values, got {text!r}")
    a, b, c = (parse_quantity(part, dimension) for part in parts)
    return a, b, c


def _antenna_offset(args: argparse.Namespace, ecef: "FloatArray") -> dict[str, object] | None:
    """Antenna phase centre for --attitude-ypr and --lever-arm (design doc 4.5)."""
    from link_lyrebird.geometry.antenna_frame import antenna_position_ecef
    from link_lyrebird.geometry.attitude import Attitude
    from link_lyrebird.geometry.frames import ecef_to_geodetic
    from link_lyrebird.units import Dimension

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
    from link_lyrebird.geometry.datum import DEFAULT_CRS, DatumError, position_converter
    from link_lyrebird.geometry.frames import geodetic_to_ecef
    from link_lyrebird.units import Dimension, UnitError, parse_quantity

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

    from link_lyrebird.ingest import IngestError, ingest_platform
    from link_lyrebird.scenario import ScenarioError, load_scenario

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


def _profile(args: argparse.Namespace) -> int:
    from link_lyrebird.geometry.datum import DatumError, GeoidGrid
    from link_lyrebird.ingest.dem import TerrainError
    from link_lyrebird.ingest.gis import RemotePathError
    from link_lyrebird.scenario import ScenarioError, load_scenario
    from link_lyrebird.terrain import open_terrain
    from link_lyrebird.units import Dimension, UnitError, parse_quantity

    try:
        scenario = load_scenario(args.scenario)
    except ScenarioError as exc:
        print(f"invalid scenario ({type(exc).__name__}):", file=sys.stderr)
        for issue in exc.issues:
            print(f"  {issue.format(exc.source)}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    env = scenario.document.environment
    try:
        ends = [
            parse_quantity(getattr(args, name), Dimension.ANGLE)
            for name in ("from_lat", "from_lon", "to_lat", "to_lon")
        ]
        terrain = open_terrain(env, env.geoid_grids)
        if terrain is None:
            raise TerrainError("the scenario has no environment.dem")
        profile = terrain.profile(*ends)
        if args.msl_datum is not None:
            if args.msl_datum not in env.geoid_grids:
                raise DatumError(f"no geoid grid for {args.msl_datum!r} in environment.geoid_grids")
            if profile.complete:
                profile = profile.with_geoid(
                    GeoidGrid(env.geoid_grids[args.msl_datum], args.msl_datum)
                )
    except (UnitError, TerrainError, DatumError, RemotePathError) as exc:
        print(f"cannot build the profile: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    def number(value: float) -> float | None:
        return None if math.isnan(value) else float(value)

    points = []
    for i in range(profile.distance_m.size):
        point: dict[str, object] = {
            "distance_m": float(profile.distance_m[i]),
            "lat_deg": math.degrees(float(profile.lat_rad[i])),
            "lon_deg": math.degrees(float(profile.lon_rad[i])),
            "terrain_m": number(float(profile.terrain_m[i])),
            "height_m": number(float(profile.height_m[i])),
            "building": bool(profile.building[i]),
        }
        if profile.undulation_m is not None:
            point["msl_m"] = number(float(profile.msl_m[i]))
        points.append(point)
    result = {
        "terrain": terrain.describe(),
        "profile": {
            "length_m": profile.length_m,
            "points": len(points),
            "complete": profile.complete,
            "building_points": int(profile.building.sum()),
            "heights": "above the WGS 84 ellipsoid; no Earth curvature applied (design doc 7.2)",
            "msl_datum": profile.datum,
        },
        "points": points,
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return EXIT_OK


def _use_utf8_output() -> None:
    """Write standard output and error as UTF-8, whatever the platform's code page.

    Paths and scenario text may hold any Unicode character (CLAUDE.md rule 13).
    On Windows, output that is piped or redirected would otherwise use the
    locale's code page (such as cp1252), which cannot hold every character and
    cannot be read back as UTF-8 by the program that started the command.
    A character that still cannot be encoded (a lone surrogate from an
    undecodable file name) is written as a backslash escape, never an error.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (ValueError, OSError):
            continue  # a stream that cannot change keeps its encoding


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``lyrebird`` command and return the process exit code.

    ``argv`` excludes the program name; ``None`` reads ``sys.argv``.
    """
    _use_utf8_output()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "validate":
        return _validate(args.scenario)
    if args.command == "position":
        return _position(args)
    if args.command == "log-summary":
        return _log_summary(args.scenario, args.platform)
    if args.command == "profile":
        return _profile(args)
    if args.command == "pattern":
        return _pattern(args)
    if args.command == "run":
        return _run(args.scenario, args.out, args.jobs)
    if args.command == "tiles":
        return _tiles(args)
    if args.command == "view" or args.command is None:
        from link_lyrebird.cli.view import run_view

        if args.command is None:
            return run_view(None, None, browser=False, port=0)
        return run_view(args.run, args.tiles, browser=args.browser, port=args.port)
    if args.command == "serve":
        return _serve(args)
    if args.command == "export":
        return run_export(args)
    raise AssertionError(f"no such command: {args.command}")  # pragma: no cover - argparse
