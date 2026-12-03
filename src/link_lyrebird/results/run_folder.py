"""The run folder (design doc section 13.1).

A run is a folder holding ``results.parquet`` (one row per link per analysis
step), ``envelopes.parquet`` (minimum and maximum envelopes of the results, for
plotting; decision 0022), ``tracks.parquet`` (each moving platform's position
and attitude per analysis step), ``measured.parquet`` if a link declares
measured data (both decision 0023), ``profiles.parquet`` if a link's model uses
terrain (decision 0024), ``patterns.parquet`` and ``buildings.parquet`` for display
(decision 0025) and ``manifest.json``. It is immutable:
writing refuses an existing folder, and the manifest is written last, so a
folder with a manifest is complete.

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

from link_lyrebird.results.envelopes import BASE_ROWS, FACTOR, build_envelopes
from link_lyrebird.results.parquet import read_parquet, write_parquet
from link_lyrebird.results.profiles import PROFILE_COLUMNS, ProfileSpool
from link_lyrebird.results.table import ResultsTable

PATTERNS_FILE = "patterns.parquet"
BUILDINGS_FILE = "buildings.parquet"
RESULTS_FILE = "results.parquet"
ENVELOPES_FILE = "envelopes.parquet"
TRACKS_FILE = "tracks.parquet"
MEASURED_FILE = "measured.parquet"
PROFILES_FILE = "profiles.parquet"
MANIFEST_FILE = "manifest.json"


class RunFolderError(ValueError):
    """A run folder cannot be written or read; the message names the folder."""


def write_run(
    folder: Path,
    table: ResultsTable,
    manifest: dict[str, object],
    run_time: datetime | None = None,
    *,
    tracks: ResultsTable | None = None,
    measured: ResultsTable | None = None,
    profiles: ProfileSpool | None = None,
    patterns: ResultsTable | None = None,
    buildings: ResultsTable | None = None,
) -> Path:
    """Write a new run folder; returns the manifest path.

    ``profiles`` is moved into the folder, so it must be on the same volume.
    """
    run_id = str(manifest["run_id"])
    try:
        folder.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise RunFolderError(
            f"{folder}: already exists; a run is never overwritten (choose another --out)"
        ) from None
    results_path = folder / RESULTS_FILE
    write_parquet(table, results_path, {"lyrebird_run_id": run_id})
    envelopes = build_envelopes(table, measured)
    envelopes_path = folder / ENVELOPES_FILE
    write_parquet(envelopes, envelopes_path, {"lyrebird_run_id": run_id})
    stored = dict(manifest)
    stored["results"] = {
        "file": RESULTS_FILE,
        "sha256": _sha256(results_path),
        "rows": table.rows,
    }
    stored["envelopes"] = {
        "file": ENVELOPES_FILE,
        "sha256": _sha256(envelopes_path),
        "rows": envelopes.rows,
        "rows_per_bin_level_0": BASE_ROWS,
        "level_factor": FACTOR,
        "meaning": "smallest (_low_) and largest (_high_) value of each plotted series over "
        "each bin of consecutive steps; for display only (design doc 11.4)",
    }
    for key, name, extra in (
        ("tracks", TRACKS_FILE, tracks),
        ("measured", MEASURED_FILE, measured),
        ("patterns", PATTERNS_FILE, patterns),
        ("buildings", BUILDINGS_FILE, buildings),
    ):
        if extra is not None:
            write_parquet(extra, folder / name, {"lyrebird_run_id": run_id})
            stored[key] = {
                "file": name,
                "sha256": _sha256(folder / name),
                "rows": extra.rows,
                "columns": {c.name: c.description for c in extra.columns},
            }
    if profiles is not None:
        path = folder / PROFILES_FILE
        profiles.path.rename(path)
        stored["profiles"] = {
            "file": PROFILES_FILE,
            "sha256": _sha256(path),
            "rows": profiles.rows,
            "columns": PROFILE_COLUMNS,
        }
    when = run_time or datetime.now(UTC)
    stored["run_time_utc"] = when.astimezone(UTC).isoformat().replace("+00:00", "Z")
    manifest_path = folder / MANIFEST_FILE
    with manifest_path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(stored, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    return manifest_path


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _read_manifest(folder: Path) -> dict[str, object]:
    try:
        manifest = json.loads((folder / MANIFEST_FILE).read_text(encoding="utf-8"))
    except OSError as exc:
        raise RunFolderError(f"{folder}: not a complete run folder (no {MANIFEST_FILE})") from exc
    assert isinstance(manifest, dict)
    return manifest


def _read_table(folder: Path, name: str, record: object, run_id: object) -> ResultsTable:
    """Read one of the folder's Parquet files, checked against its manifest record."""
    path = folder / name
    expected = record.get("sha256") if isinstance(record, dict) else None
    try:
        actual = _sha256(path)
    except OSError as exc:
        raise RunFolderError(f"{path}: cannot read it: {exc.strerror or exc}") from exc
    if actual != expected:
        raise RunFolderError(f"{path}: does not match the hash in {MANIFEST_FILE}")
    table, metadata = read_parquet(path)
    if metadata.get("lyrebird_run_id") != run_id:
        raise RunFolderError(f"{path}: run identifier differs from the manifest's")
    return table


def verify_run(folder: Path) -> dict[str, object]:
    """The manifest, after checking every data file against its hash there."""
    manifest = _read_manifest(folder)
    for key in ("results", "envelopes", "tracks", "measured", "profiles", "patterns", "buildings"):
        record = manifest.get(key)
        if not isinstance(record, dict):
            continue
        path = folder / str(record["file"])
        try:
            actual = _sha256(path)
        except OSError as exc:
            raise RunFolderError(f"{path}: cannot read it: {exc.strerror or exc}") from exc
        if actual != record["sha256"]:
            raise RunFolderError(f"{path}: does not match the hash in {MANIFEST_FILE}")
    return manifest


def read_run(folder: Path) -> tuple[ResultsTable, dict[str, object]]:
    """Read a run's results, checking the file against the manifest's hash."""
    manifest = _read_manifest(folder)
    table = _read_table(folder, RESULTS_FILE, manifest.get("results"), manifest.get("run_id"))
    return table, manifest


def read_envelopes(folder: Path) -> ResultsTable:
    """Read a run's envelopes, checking the file against the manifest's hash.

    A run written before Stage 10 has none; :func:`read_run` still reads it.
    """
    manifest = _read_manifest(folder)
    if "envelopes" not in manifest:
        raise RunFolderError(f"{folder}: the run was written before envelopes were stored")
    return _read_table(folder, ENVELOPES_FILE, manifest["envelopes"], manifest.get("run_id"))


def read_tracks(folder: Path) -> ResultsTable:
    """Read a run's platform tracks, checking the file against the manifest's hash.

    A run written before Stage 11 has none; :func:`read_run` still reads it.
    """
    manifest = _read_manifest(folder)
    if "tracks" not in manifest:
        raise RunFolderError(
            f"{folder}: the run was written before platform tracks were stored; run it again"
        )
    return _read_table(folder, TRACKS_FILE, manifest["tracks"], manifest.get("run_id"))


def read_measured_steps(folder: Path) -> ResultsTable | None:
    """Read a run's measured values per step, or None if no link declares measured data."""
    manifest = _read_manifest(folder)
    if "measured" not in manifest:
        return None
    return _read_table(folder, MEASURED_FILE, manifest["measured"], manifest.get("run_id"))


def read_display_table(folder: Path, key: str) -> ResultsTable | None:
    """The run's ``patterns`` or ``buildings``, or None if it stores none (or is older)."""
    name = {"patterns": PATTERNS_FILE, "buildings": BUILDINGS_FILE}[key]
    manifest = _read_manifest(folder)
    if key not in manifest:
        return None
    return _read_table(folder, name, manifest[key], manifest.get("run_id"))
