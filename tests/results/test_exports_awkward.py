"""Exports of -inf, flagged and missing rows, two links, and no known UTC (decision 0023).

A real run's table is edited and stored again: one step's worst margin becomes
-inf, one step is flagged and one is missing. The second link is a copy.
"""

import csv
import json
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import australia_linear_grid

from link_lyrebird.cli.main import EXIT_INVALID_INPUT, EXIT_OK, main
from link_lyrebird.pipeline import compute_run
from link_lyrebird.results import Column, ResultsTable, write_run
from link_lyrebird.scenario import load_scenario

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "free-space" / "scenario.yaml"
INFINITE, FLAGGED, MISSING = 10, 20, 30


def _edited(table: ResultsTable, link_id: str) -> ResultsTable:
    columns: list[Column] = []
    for c in table.columns:
        values = c.values
        if c.name == "link_id":
            values = np.full(table.rows, link_id, dtype=object)
        elif c.name == "flags":
            values = tuple(("odd",) if i == FLAGGED else () for i in range(table.rows))
        elif c.name in ("margin_min_db", "rx_power_min_dbm"):
            values = np.array(values, dtype=np.float64)
            values[INFINITE], values[MISSING] = -np.inf, np.nan
        columns.append(replace(c, values=values))
    return ResultsTable(tuple(columns))


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = compute_run(load_scenario(EXAMPLE))
    table = ResultsTable.concat([_edited(out.table, "c2_uplink"), _edited(out.table, "second")])
    manifest = json.loads(json.dumps(out.manifest))
    manifest["links"].append({**manifest["links"][0], "id": "second"})
    path = tmp_path_factory.mktemp("awkward") / "run"
    write_run(path, table, manifest, tracks=out.tracks)
    return path


@pytest.mark.unit
@pytest.mark.req("CONV-13.1-03")
@pytest.mark.req("CONV-10.2-02")
def test_infinite_flagged_and_missing_rows_survive(folder: Path, tmp_path: Path) -> None:
    def export(name: str, *args: str) -> Path:
        command = ["export", args[0], str(folder), "--out", str(tmp_path / name), *args[1:]]
        assert main(command) == EXIT_OK
        return tmp_path / name

    rows = list(csv.DictReader(export("r.csv", "csv").read_text(encoding="utf-8").splitlines()))
    assert rows[INFINITE]["margin_min_db"] == "-inf" and rows[MISSING]["margin_min_db"] == ""
    assert rows[FLAGGED]["flags"] == "odd"
    with sqlite3.connect(export("r.gpkg", "gpkg")) as db:
        stored = db.execute("SELECT margin_min_db, flags, link_id FROM link_track").fetchall()
    db.close()
    assert len(stored) == 122 and {r[2] for r in stored} == {"c2_uplink", "second"}
    assert stored[INFINITE][0] == -np.inf and stored[MISSING][0] is None
    assert stored[FLAGGED][1] == "odd"
    czml = json.loads(export("r.czml", "czml").read_text(encoding="utf-8"))
    line = next(p for p in czml if p["id"] == "link/second")["polyline"]
    # Edge steps are null: hidden, visible, hidden (missing), visible, hidden.
    assert [i["boolean"] for i in line["show"]] == [False, True, False, True, False]
    flagged = next(p for p in czml if p["id"] == "flag/second")["polyline"]["show"]
    assert [i["interval"] for i in flagged if i["boolean"]] == [
        "2026-01-01T00:00:19.500000000Z/2026-01-01T00:00:20.500000000Z"
    ]
    failed = {"rgba": [226, 80, 138, 255]}  # --globe-failed #e2508a, docs/ui/tokens
    low = [i for i in line["material"] if i.get("polylineDash", {}).get("color") == failed]
    assert [i["interval"][:22] for i in low] == ["2026-01-01T00:00:09.50"]
    grid = str(australia_linear_grid(tmp_path / "grid.gtx"))
    root = ET.parse(export("r.kml", "kml", "--geoid-grid", grid)).getroot()
    gx = "{http://www.google.com/kml/ext/2.2}"
    cells = next(
        [v.text or "" for v in a]
        for a in root.iter(f"{gx}SimpleArrayData")
        if a.get("name") == "margin_min_db second"
    )
    assert cells[INFINITE] == "-INF" and cells[MISSING] == ""
    outages = export("o.csv", "outages").read_text(encoding="utf-8").splitlines()
    found = [(r["kind"], r["start_s"]) for r in csv.DictReader(outages) if r["link_id"] == "second"]
    assert found == [
        ("no_data", "-0.5"),
        ("outage", "9.5"),
        ("no_data", "29.5"),
        ("no_data", "59.5"),
    ]
    export("p.png", "plot", "--link", "second")


@pytest.mark.unit
@pytest.mark.req("CONV-13.2-06")
def test_requests_that_cannot_be_met_are_refused(
    folder: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for args, message in (
        (["budget", "--at", "3 s"], "name one of"),
        (["budget", "--at", "3 s", "--link", "absent"], "no link 'absent'"),
        (["comparison"], "no link declares measured data"),
        (["outages", "--threshold", "3"], "--threshold"),
    ):
        assert main(["export", args[0], str(folder), *args[1:]]) == EXIT_INVALID_INPUT
        assert message in capsys.readouterr().err


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-06")
def test_utc_past_the_leap_second_table(
    folder: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The table expires at 00:00:00 on 2026-01-01 and nothing is assumed, so a step
    after it has no UTC: empty in CSV, refused in CZML. The epoch is moved just before."""
    import shutil

    late = tmp_path / "late"
    shutil.copytree(folder, late)
    manifest = json.loads((late / "manifest.json").read_text(encoding="utf-8"))
    manifest["leap_seconds"]["expires"] = "2026-01-01"
    manifest["scenario"]["epoch_utc"] = "2025-12-31T23:59:30Z"
    (late / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert main(["export", "outages", str(late)]) == EXIT_OK
    rows = list(csv.DictReader(capsys.readouterr().out.splitlines()))
    assert rows[0]["start_utc"].startswith("2025-12-31T23:59:29.5")
    assert rows[3]["start_s"] == "59.5" and rows[3]["start_utc"] == ""
    assert main(["export", "czml", str(late), "--out", str(tmp_path / "x.czml")]) == 1
    assert "expiry" in capsys.readouterr().err
