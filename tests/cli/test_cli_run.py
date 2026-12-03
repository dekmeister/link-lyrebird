"""``lyrebird run`` and ``lyrebird export csv`` end to end (Stage 6; design doc section 13).

The scenario is examples/free-space, the runnable free-space variant of the
design doc example (decision 0013), copied to a folder whose path has spaces
and non-ASCII characters.
"""

import csv
import io
import json
import math
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from link_lyrebird.cli.main import EXIT_INVALID_INPUT, EXIT_OK, main
from link_lyrebird.pipeline import RESULT_COLUMNS, compute_run
from link_lyrebird.results import read_run
from link_lyrebird.results.table import UNIT_SUFFIXES
from link_lyrebird.scenario import load_scenario

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "free-space"


@pytest.fixture
def example(tmp_path: Path) -> Path:
    folder = tmp_path / "example run ünï"
    shutil.copytree(EXAMPLE, folder)
    return folder / "scenario.yaml"


def run(scenario: Path, out: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    assert main(["run", str(scenario), "--out", str(out)]) == EXIT_OK, capsys.readouterr().err
    result: dict[str, Any] = json.loads(capsys.readouterr().out)
    return result


@pytest.mark.e2e
@pytest.mark.req("CONV-13-01")
@pytest.mark.req("CONV-13.1-01")
@pytest.mark.req("CONV-13.1-02")
@pytest.mark.req("CONV-13.1-03")
@pytest.mark.req("CONV-13.1-04")
@pytest.mark.req("CONV-11.2-07")
def test_run_folder_schema_units_and_nulls(
    example: Path, capsys: pytest.CaptureFixture[str], core_dependency: Callable[[str], Any]
) -> None:
    """PLAN.md Stage 6: lyrebird run on the example scenario produces a run folder
    whose schema, units-in-names and null handling match design doc section 13."""
    pq = core_dependency("pyarrow.parquet")
    folder = example.parent / "runs" / "first"
    summary = run(example, folder, capsys)
    assert summary["rows"] == 61 and summary["links"] == ["c2_uplink"]
    # The envelopes were added in Stage 10 (decision 0022) and the tracks in Stage 11
    # (decision 0023), and the patterns in Stage 13 (decision 0025), all by the owner's ruling.
    assert sorted(p.name for p in folder.iterdir()) == [
        "envelopes.parquet",
        "manifest.json",
        "patterns.parquet",
        "results.parquet",
        "tracks.parquet",
    ]
    arrow = pq.read_table(folder / "results.parquet")
    assert tuple(arrow.schema.names) == RESULT_COLUMNS
    for field in arrow.schema:
        # The diffraction parameter has no unit: the one exception (owner, decision 0025).
        if str(field.type) == "double" and field.name != "bullington_nu":
            assert field.name.endswith(UNIT_SUFFIXES), field.name
    # The first and last 1 s windows reach before and after the log: null, not zero.
    p = arrow.column("rx_power_min_dbm").to_pylist()
    assert p[0] is None and p[-1] is None and all(v is not None for v in p[1:-1])
    assert arrow.column("margin_mean_db").null_count == 2
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for key in ("scenario", "inputs", "software", "links", "timeline", "run_time_utc", "results"):
        assert key in manifest
    assert manifest["scenario"]["text"] == example.read_text(encoding="utf-8")
    assert manifest["inputs"][0]["role"] == "log uav1"
    assert manifest["links"][0]["propagation"]["primary"]["implementation"]
    assert arrow.schema.metadata[b"lyrebird_run_id"].decode() == manifest["run_id"]
    table, again = read_run(folder)
    assert again == manifest and table.rows == 61


@pytest.mark.e2e
@pytest.mark.req("CONV-2-05")
@pytest.mark.req("CONV-13.1-05")
def test_runs_are_byte_identical_and_immutable(
    example: Path, capsys: pytest.CaptureFixture[str], core_dependency: Callable[[str], Any]
) -> None:
    """PLAN.md Stage 6: running twice gives byte-identical result files; changing
    one input byte changes the manifest hash."""
    core_dependency("pyarrow")
    first, second = example.parent / "r1", example.parent / "r2"
    a, b = run(example, first, capsys), run(example, second, capsys)
    assert (first / "results.parquet").read_bytes() == (second / "results.parquet").read_bytes()
    assert a["run_id"] == b["run_id"]
    # A run folder is never overwritten.
    assert main(["run", str(example), "--out", str(first)]) == EXIT_INVALID_INPUT
    assert "never overwritten" in capsys.readouterr().err
    log = example.parent / "logs" / "uav1.csv"
    data = bytearray(log.read_bytes())
    data[-3] = ord("1") if data[-3] != ord("1") else ord("2")
    log.write_bytes(bytes(data))
    c = run(example, example.parent / "r3", capsys)
    m1 = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    m3 = json.loads((example.parent / "r3" / "manifest.json").read_text(encoding="utf-8"))
    assert m1["inputs_sha256"] != m3["inputs_sha256"] and c["run_id"] != a["run_id"]
    assert m1["inputs"][0]["sha256"] != m3["inputs"][0]["sha256"]
    # Default folder: runs/<run id> beside the scenario.
    assert main(["run", str(example)]) == EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert Path(out["folder"]) == example.parent / "runs" / out["run_id"]


@pytest.mark.e2e
@pytest.mark.req("CONV-13.2-01")
@pytest.mark.req("CONV-13-01")
def test_export_csv_equals_the_run_folder(
    example: Path, capsys: pytest.CaptureFixture[str], core_dependency: Callable[[str], Any]
) -> None:
    core_dependency("pyarrow")
    folder = example.parent / "r"
    summary = run(example, folder, capsys)
    out = example.parent / "results.csv"
    assert main(["export", "csv", str(folder), "--out", str(out)]) == EXIT_OK
    rows = list(csv.reader(io.StringIO(out.read_text(encoding="utf-8"))))
    table, _ = read_run(folder)
    assert rows[0] == ["run_id", *RESULT_COLUMNS]
    assert all(r[0] == summary["run_id"] for r in rows[1:])
    p = table.column("rx_power_min_dbm").values
    for i, r in enumerate(rows[1:]):
        cell = r[1 + RESULT_COLUMNS.index("rx_power_min_dbm")]
        assert (cell == "" and math.isnan(p[i])) or float(cell) == p[i]
    # Standard output gives the same bytes; an existing file is not overwritten.
    assert main(["export", "csv", str(folder)]) == EXIT_OK
    assert capsys.readouterr().out == out.read_text(encoding="utf-8")
    assert main(["export", "csv", str(folder), "--out", str(out)]) == EXIT_INVALID_INPUT
    assert main(["export", "csv", str(example.parent)]) == EXIT_INVALID_INPUT
    # A tampered results file is refused.
    (folder / "results.parquet").write_bytes(b"x" + (folder / "results.parquet").read_bytes())
    assert main(["export", "csv", str(folder)]) == EXIT_INVALID_INPUT
    assert "hash" in capsys.readouterr().err


@pytest.mark.e2e
def test_run_reports_scenario_and_run_errors(
    example: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = example.parent / "broken.yaml"
    broken.write_text(
        example.read_text(encoding="utf-8").replace("  gap_limit: 0.5 s\n", ""), encoding="utf-8"
    )
    assert main(["run", str(broken)]) == EXIT_INVALID_INPUT
    assert "gap_limit" in capsys.readouterr().err
    p528 = example.parent / "p528.yaml"
    p528.write_text(
        example.read_text(encoding="utf-8").replace(
            "{model: itu_p525}", "{model: itu_p528, time_percent: 50}"
        ),
        encoding="utf-8",
    )
    assert main(["run", str(p528)]) == EXIT_INVALID_INPUT
    assert "needs msl_datum, polarisation" in capsys.readouterr().err


@pytest.mark.unit
@pytest.mark.req("CONV-11.2-04")
def test_example_in_memory_matches_its_configuration(example: Path) -> None:
    out = compute_run(load_scenario(example))
    timeline = out.manifest["timeline"]
    assert isinstance(timeline, dict)
    assert timeline["fast_step_s"] == 0.1 and timeline["analysis_step_s"] == 1.0
    assert np.all(out.table.column("samples").values == 10)
