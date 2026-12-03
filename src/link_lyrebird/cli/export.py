"""``lyrebird export``: write a stored run in another format (design doc 13.2; decision 0023)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def add_export_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``export`` command and its formats."""
    export = commands.add_parser(
        "export",
        help="export a run folder",
        description="Write a stored run in another format. Every export reads only the run "
        "folder, carries the run identifier and never overwrites a file.",
    )
    formats = export.add_subparsers(dest="format", metavar="FORMAT", required=True)

    def add(name: str, text: str, detail: str, out: str) -> argparse.ArgumentParser:
        parser = formats.add_parser(name, help=text, description=detail)
        parser.add_argument("run", type=Path, help="run folder")
        parser.add_argument("--out", type=Path, required=out != "optional", help="file to create")
        return parser

    stdout = " Writes to standard output unless --out names a file."
    add(
        "csv",
        "results as CSV, one row per link per analysis step",
        "Write a run's results as CSV, with the run identifier in the first column. Missing "
        "values are empty cells." + stdout,
        "optional",
    )
    add(
        "parquet",
        "results as Parquet, with the run identifier as a column",
        "Write a run's results as one Parquet file with a run_id column.",
        "needed",
    )
    add(
        "gpkg",
        "GeoPackage track with link attributes",
        "Write one point per link per step per moving platform, with every results column "
        "(WGS 84, ellipsoidal heights, EPSG:4979).",
        "needed",
    )
    add(
        "czml",
        "CZML for 3D replay",
        "Write platform positions and orientations and link lines coloured by the worst margin. "
        "It holds no margin numbers.",
        "needed",
    )
    kml = add(
        "kml",
        "KML tracks",
        "Write platform tracks with the worst margin at each step. KML altitudes are above the "
        "EGM96 geoid, so an EGM96 grid is required.",
        "needed",
    )
    kml.add_argument("--geoid-grid", type=Path, required=True, help="EGM96 geoid grid")
    outages = add(
        "outages",
        "outage intervals as CSV",
        "Write every interval whose margin is below the threshold, and every interval with no "
        "data. Times are good to one analysis step." + stdout,
        "optional",
    )
    outages.add_argument(
        "--statistic",
        choices=("min", "mean", "max"),
        default="min",
        help="which of the step's margins to test (default min, the worst)",
    )
    outages.add_argument("--threshold", default="0 dB", help="e.g. '--threshold=3 dB' (default 0)")
    budget = add(
        "budget",
        "link budget at one time, as CSV or PDF",
        "Write every stored term of the step nearest the given time. A file ending in .pdf is a "
        "PDF; otherwise CSV." + stdout,
        "optional",
    )
    budget.add_argument(
        "--at", required=True, help="seconds from the epoch ('12 s') or UTC (2026-01-01T00:00:12Z)"
    )
    budget.add_argument("--link", default=None, help="link id (needed if the run has several)")
    plot = add(
        "plot",
        "plot one link's series as PNG or SVG",
        "Plot a series against time; the file name must end in .png or .svg.",
        "needed",
    )
    plot.add_argument("--series", choices=("margin", "rx_power", "snr"), default="margin")
    plot.add_argument("--link", default=None, help="link id (needed if the run has several)")
    add(
        "comparison",
        "compare the prediction with measured levels",
        "Print residual statistics (measured minus predicted) as JSON for every link that "
        "declares measured data; --out also writes the per-step residuals as CSV.",
        "optional",
    )


def _emit(text: str, out: Path | None) -> None:
    from link_lyrebird.results.exports.data import write_new

    if out is not None:
        write_new(out, text.encode("utf-8"))
        return
    # Bytes, so Windows does not turn the line ends into CRLF.
    sys.stdout.flush()
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.flush()


def _write(args: argparse.Namespace) -> None:
    from link_lyrebird.results import results_csv
    from link_lyrebird.results.exports.data import ExportError, load_run_data, write_new

    run = load_run_data(args.run)
    out: Path | None = args.out
    if args.format == "csv":
        _emit(results_csv(run.table, run.run_id), out)
    elif args.format == "outages":
        from link_lyrebird.results.exports.outages import outages_csv
        from link_lyrebird.units import Dimension, UnitError, parse_quantity

        try:
            threshold_db = parse_quantity(args.threshold, Dimension.LOSS)
        except UnitError as exc:
            raise ExportError(f"--threshold: {exc}") from exc
        _emit(outages_csv(run, args.statistic, threshold_db), out)
    elif args.format == "budget":
        from link_lyrebird.results.exports.budget import budget_at, budget_csv

        budget = budget_at(run, args.link, args.at)
        if out is not None and out.suffix.lower() == ".pdf":
            from link_lyrebird.results.exports.figures import budget_pdf

            write_new(out, budget_pdf(run, budget))
        else:
            _emit(budget_csv(run, budget), out)
    elif args.format == "comparison":
        from link_lyrebird.results.exports.comparison import (
            comparison_csv,
            comparisons,
            statistics,
        )

        items = comparisons(run)
        if out is not None:
            write_new(out, comparison_csv(run, items).encode("utf-8"))
        summary = {"run_id": run.run_id, "links": [statistics(one) for one in items]}
        print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
    else:
        assert out is not None
        if args.format == "parquet":
            from link_lyrebird.results.exports.parquet_export import export_parquet

            export_parquet(run, out)
        elif args.format == "gpkg":
            from link_lyrebird.results.exports.gpkg import export_gpkg

            export_gpkg(run, out)
        elif args.format == "czml":
            from link_lyrebird.results.exports.czml import czml_text

            write_new(out, czml_text(run).encode("utf-8"))
        elif args.format == "kml":
            from link_lyrebird.results.exports.kml import kml_bytes

            write_new(out, kml_bytes(run, args.geoid_grid))
        else:
            from link_lyrebird.results.exports.figures import plot_bytes

            kind = out.suffix.lower().lstrip(".")
            if kind not in ("png", "svg"):
                raise ExportError(f"{out}: a plot file name must end in .png or .svg")
            write_new(out, plot_bytes(run, args.link, args.series, kind))


def run_export(args: argparse.Namespace) -> int:
    """Run one export; 0 on success, 1 if the run or the request was refused."""
    from link_lyrebird.ingest.gis import RemotePathError
    from link_lyrebird.results import RunFolderError
    from link_lyrebird.results.exports.data import ExportError

    try:
        _write(args)
    except (ExportError, RunFolderError, RemotePathError) as exc:
        print(f"cannot export: {exc}", file=sys.stderr)
        return 1
    return 0
