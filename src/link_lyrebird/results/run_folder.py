"""The run folder (design doc section 13.1).

A run is a folder holding ``results.parquet`` (one row per link per analysis
step) and ``manifest.json``. It is immutable: writing refuses an existing
folder, and the manifest is written last, so a folder with a manifest is
complete.

The manifest records the scenario as run, a SHA-256 of every input file,
the software versions, each model's standard and implementation, the
results file's hash and the run time (design doc 13.1). The run time is the
only wall-clock value, and it is in the manifest only: the results file is
byte-identical for the same inputs and version.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from link_lyrebird.results.parquet import read_parquet, write_parquet
from link_lyrebird.results.table import ResultsTable

RESULTS_FILE = "results.parquet"
MANIFEST_FILE = "manifest.json"


class RunFolderError(ValueError):
    """A run folder cannot be written or read; the message names the folder."""


def write_run(
    folder: Path,
    table: ResultsTable,
    manifest: dict[str, object],
    run_time: datetime | None = None,
) -> Path:
    """Write a new run folder; returns the manifest path."""
    run_id = str(manifest["run_id"])
    try:
        folder.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise RunFolderError(
            f"{folder}: already exists; a run is never overwritten (choose another --out)"
        ) from None
    results_path = folder / RESULTS_FILE
    write_parquet(table, results_path, {"lyrebird_run_id": run_id})
    stored = dict(manifest)
    stored["results"] = {
        "file": RESULTS_FILE,
        "sha256": hashlib.sha256(results_path.read_bytes()).hexdigest(),
        "rows": table.rows,
    }
    when = run_time or datetime.now(UTC)
    stored["run_time_utc"] = when.astimezone(UTC).isoformat().replace("+00:00", "Z")
    manifest_path = folder / MANIFEST_FILE
    with manifest_path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(stored, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    return manifest_path


def read_run(folder: Path) -> tuple[ResultsTable, dict[str, object]]:
    """Read a run folder, checking the results file against the manifest's hash."""
    manifest_path = folder / MANIFEST_FILE
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RunFolderError(f"{folder}: not a complete run folder (no {MANIFEST_FILE})") from exc
    results_path = folder / RESULTS_FILE
    results = manifest.get("results", {})
    data = results_path.read_bytes()
    if hashlib.sha256(data).hexdigest() != results.get("sha256"):
        raise RunFolderError(f"{results_path}: does not match the hash in {MANIFEST_FILE}")
    table, metadata = read_parquet(results_path)
    if metadata.get("lyrebird_run_id") != manifest.get("run_id"):
        raise RunFolderError(f"{results_path}: run identifier differs from the manifest's")
    return table, manifest
