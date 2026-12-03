"""Stage 11 frozen check: every export format is written by the executable and re-read.

This proves that matplotlib (with its fonts) and the GeoPackage writer are
bundled. Each file must equal the one the library writes from the same run
folder, and each is re-read by its own parser. The folder has spaces and
non-ASCII characters.
"""

import csv
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from synthetic.geoid import australia_linear_grid

from link_lyrebird.cli.main import EXIT_OK, main

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "free-space"


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-13.2-08")
def test_every_export_from_the_executable(frozen_exe: Path, tmp_path: Path) -> None:
    folder = tmp_path / "frozen exports ünï"
    shutil.copytree(EXAMPLE, folder)
    scenario = folder / "scenario.yaml"
    first = (folder / "logs" / "uav1.csv").read_text(encoding="utf-8").splitlines()[1]
    start_s = float(first.split(",")[0])
    (folder / "logs" / "rssi.csv").write_text(
        "t,rssi\n" + "".join(f"{start_s + i!r},-60\n" for i in range(1, 50)), encoding="utf-8"
    )
    scenario.write_text(
        scenario.read_text(encoding="utf-8").rstrip()
        + "\n    measured: {path: logs/rssi.csv, time_base: GPS,\n"
        "      time: {column: t, format: seconds},\n"
        "      value: {column: rssi, quantity: rx_power, unit: dBm}}\n",
        encoding="utf-8",
    )
    env = {"PATH": str(folder)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "USERPROFILE"):
            if name in os.environ:
                env[name] = os.environ[name]

    def lyrebird(*args: str) -> str:
        result = subprocess.run(
            [str(frozen_exe), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=folder,
            timeout=300,
            check=False,
        )
        assert result.returncode == 0, (args, result.stderr)
        return result.stdout

    run = folder / "run"
    lyrebird("run", str(scenario), "--out", str(run))
    run_id = json.loads((run / "manifest.json").read_text(encoding="utf-8"))["run_id"]
    grid = australia_linear_grid(folder / "grid.gtx")
    cases = {
        "r.csv": ["csv"],
        "r.parquet": ["parquet"],
        "r.gpkg": ["gpkg"],
        "r.czml": ["czml"],
        "r.kml": ["kml", "--geoid-grid", str(grid)],
        "o.csv": ["outages"],
        "b.csv": ["budget", "--at", "30 s"],
        "b.pdf": ["budget", "--at", "30 s"],
        "p.png": ["plot"],
        "p.svg": ["plot", "--series", "rx_power"],
        "c.csv": ["comparison"],
    }
    for name, (kind, *rest) in cases.items():
        lyrebird("export", kind, str(run), "--out", str(folder / name), *rest)
        plain = folder / f"unfrozen-{name}"
        assert main(["export", kind, str(run), "--out", str(plain), *rest]) == EXIT_OK
        assert (folder / name).read_bytes() == plain.read_bytes(), name
    for name in ("r.csv", "o.csv", "b.csv", "c.csv"):
        rows = list(csv.DictReader((folder / name).read_text(encoding="utf-8").splitlines()))
        assert rows and {r["run_id"] for r in rows} == {run_id}, name
    import pyarrow.parquet as pq

    assert pq.read_table(folder / "r.parquet").num_rows == 61
    with sqlite3.connect(folder / "r.gpkg") as db:
        assert db.execute("SELECT count(*) FROM link_track").fetchone() == (61,)
    db.close()
    assert json.loads((folder / "r.czml").read_text(encoding="utf-8"))[0]["id"] == "document"
    ET.parse(folder / "r.kml")
    ET.parse(folder / "p.svg")
    assert (folder / "p.png").read_bytes().startswith(b"\x89PNG")
    assert (folder / "b.pdf").read_bytes().startswith(b"%PDF")
    summary = json.loads(lyrebird("export", "comparison", str(run)))
    assert summary["links"][0]["steps_compared"] == 49
