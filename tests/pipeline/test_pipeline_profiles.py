"""Stored path profiles (PLAN.md Stage 12; decision 0024)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest
from cli.test_cli_profile import BUILDING, write_terrain_scenario
from pipeline.test_pipeline_parallel import _scenario

from link_lyrebird import pipeline
from link_lyrebird.cli.main import main
from link_lyrebird.pipeline import RunError, compute_run
from link_lyrebird.results.profiles import read_profile_step
from link_lyrebird.scenario import load_scenario

KEYS = "  gap_limit: 0.5 s\n  analysis_step: 1 s\n"
# Design doc 7.3 and decision 0019: a_e = 4/3 R1, R1 = (2a + b) / 3 of WGS 84.
A_E_M = 4 / 3 * (2 * 6378137.0 + 6356752.314245) / 3
WAVELENGTH_M = 299_792_458.0 / 1.35e9


@pytest.fixture(scope="module")
def flat_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("profiles ünï")
    assert main(["run", str(write_terrain_scenario(folder)), "--out", str(folder / "run")]) == 0
    assert not list(folder.glob(".lyrebird*"))  # the spool file was moved
    return folder / "run"


@pytest.mark.construct
@pytest.mark.req("CONV-13.1-10")
def test_flat_profile_matches_the_hand_formulas(flat_run: Path) -> None:
    table = pq.read_table(flat_run / "profiles.parquet").to_pydict()
    rows = [i for i, step in enumerate(table["step"]) if step == 2]
    d = table["distance_m"][rows[-1]]
    # The orbit is a 3000 m circle in the horizontal plane 515 m above the ellipsoid, and at
    # step 2 the aircraft is 0.033 rad from north of its centre. With the meridian radius
    # M = a (1 - e^2) / (1 - e^2 sin^2 lat)^1.5 at 30 S (e^2 = 0.00669437999014), the ground
    # distance is 3000 M / (M + 515), and the circle is 3000^2 / (2 (M + 515)) above the
    # height at its centre. Left out: the prime vertical's 0.5 % larger radius, weighted by
    # sin^2(0.033) = 0.1 %, and terms of order d^4 / M^3: both under 1e-5 m.
    meridian_m = 6378137.0 * (1 - 0.00669437999014) / (1 - 0.00669437999014 * 0.25) ** 1.5
    assert d == pytest.approx(3000.0 * meridian_m / (meridian_m + 515.0), abs=1e-3)
    rise_m = 3000.0**2 / (2 * (meridian_m + 515.0))
    assert [table["point"][i] for i in rows] == list(range(len(rows)))
    buildings = 0
    for i in rows:
        x = table["distance_m"][i]
        # The DEM is 50 m everywhere, and the building adds 25 m (tests/cli/test_cli_profile.py).
        assert table["terrain_m"][i] == pytest.approx(50.0, abs=1e-4)  # float32 DEM
        inside = table["building"][i] == 1
        buildings += inside
        assert table["height_m"][i] == pytest.approx(75.0 if inside else 50.0, abs=1e-4)
        # Closed forms; the tolerances are float64 rounding of these magnitudes.
        assert table["bulge_m"][i] == pytest.approx(x * (d - x) / (2 * A_E_M), abs=1e-9)
        # gcs/mast is at 215 m. The tolerance is the log's written precision.
        assert table["ray_height_m"][i] == pytest.approx(215.0 + (300.0 + rise_m) * x / d, abs=1e-3)
        assert table["fresnel_radius_m"][i] == pytest.approx(
            math.sqrt(WAVELENGTH_M * x * (d - x) / d), abs=1e-9
        )
    assert math.degrees(min(table["lon_rad"])) < BUILDING.lon_min_deg


@pytest.mark.construct
def test_profile_agrees_with_the_stored_clearance(flat_run: Path) -> None:
    """The stored profile is the one the model used: its worst point gives the run's clearance."""
    results = pq.read_table(flat_run / "results.parquet").to_pydict()
    for row, step in enumerate(results["step"]):
        p = read_profile_step(flat_run / "profiles.parquet", "up", step)
        col = {c.name: np.asarray(c.values) for c in p.columns if c.name != "link_id"}
        clear = col["ray_height_m"] - (col["height_m"] + col["bulge_m"])
        inner = slice(1, -1)
        worst = int(np.argmin(clear[inner] / col["fresnel_radius_m"][inner])) + 1
        assert clear[worst] == pytest.approx(results["clearance_m"][row], abs=1e-9)
        assert col["fresnel_radius_m"][worst] == pytest.approx(
            results["fresnel_radius_m"][row], abs=1e-9
        )


@pytest.mark.e2e
def test_serial_and_parallel_profiles_are_the_same_bytes(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path, True, KEYS)
    for jobs in ("1", "2"):
        out = str(tmp_path / f"run{jobs}")
        assert main(["run", str(scenario), "--out", out, "--jobs", jobs]) == 0
    one = (tmp_path / "run1" / "profiles.parquet").read_bytes()
    assert one == (tmp_path / "run2" / "profiles.parquet").read_bytes()
    manifest = json.loads((tmp_path / "run1" / "manifest.json").read_text(encoding="utf-8"))
    table = pq.read_table(tmp_path / "run1" / "profiles.parquet")
    assert manifest["profiles"]["rows"] == table.num_rows
    # Added when the file is closed, so it is in the file's footer, not the Arrow schema.
    footer = pq.read_metadata(tmp_path / "run1" / "profiles.parquet").metadata
    assert footer[b"lyrebird_run_id"].decode() == manifest["run_id"]
    # The 2 s dropout (log rows 150 to 169, 15 s to 17 s) has no profile; others do, per link.
    steps = {link: set() for link in ("up", "up2")}
    for link, step in zip(*(table.column(c).to_pylist() for c in ("link_id", "step")), strict=True):
        steps[link].add(step)
    assert 16 not in steps["up"]
    assert {0, 14, 18, 30} <= steps["up"] == steps["up2"]
    assert read_profile_step(tmp_path / "run1" / "profiles.parquet", "up", 16).rows == 0


@pytest.mark.unit
def test_a_failed_run_leaves_no_spool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario = load_scenario(_scenario(tmp_path, True, KEYS, samples=31))

    def fail(*_: object) -> None:
        raise RunError("late failure")

    monkeypatch.setattr(pipeline, "_tracks_table", fail)
    with pytest.raises(RunError, match="late failure"):
        compute_run(scenario, profile_spool=tmp_path / "spool.tmp")
    assert not (tmp_path / "spool.tmp").exists()


@pytest.mark.unit
def test_no_profiles_without_terrain(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path, False, "  gap_limit: 0.5 s\n", samples=31)
    assert main(["run", str(scenario), "--out", str(tmp_path / "run")]) == 0
    assert not (tmp_path / "run" / "profiles.parquet").exists()
