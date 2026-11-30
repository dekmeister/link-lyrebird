"""ITM in the run pipeline (PLAN.md Stage 9; decision 0021).

Scenario: the ground station ``gcs`` (30 S 140 E, 215 m above the WGS 84
ellipsoid) and an aircraft on a 2 km circular orbit 1000 m above it, logged at
10 Hz; a synthetic geoid with N = 20 m everywhere, so a height above mean sea
level is the ellipsoidal height minus 20 m; and a flat synthetic DEM 180 m
above mean sea level (200 m above the ellipsoid). ITM is the primary model
with only ``msl_datum`` given, so every other key takes its default.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import write_gtx
from synthetic.logs import circular_orbit, sample_times_ns
from synthetic.scenarios import GCS, write_link_scenario
from synthetic.terrain import flat, write_geographic_dem

from link_lyrebird.geometry import ecef_to_geodetic, geodesic_inverse
from link_lyrebird.pipeline import compute_run
from link_lyrebird.propagation.itm import DEFAULTS, call_itm_p2p
from link_lyrebird.scenario import ScenarioError, load_scenario

N_M = 20.0
DEM_MSL_M = 180.0
ITM = "{model: ntia_itm, msl_datum: EGM96}"
P528_WITH_CLIMATE = "{model: itu_p528, polarisation: vertical, msl_datum: EGM96, climate: desert}"


def _environment(tmp_path: Path, height_msl_m: float = DEM_MSL_M) -> str:
    write_gtx(tmp_path / "geoid.gtx", -31.0, 139.0, 0.5, 5, 5, lambda la, lo: la * 0.0 + N_M)
    write_geographic_dem(
        tmp_path / "dem.tif", flat(height_msl_m), west_deg=139.94, north_deg=-29.94,
        step_deg=0.0005, columns=440, rows=240,
    )  # fmt: skip
    return (
        "environment:\n"
        "  dem: {path: dem.tif, vertical_datum: EGM96, kind: DTM}\n"
        "  geoid_grids: {EGM96: geoid.gtx}\n"
    )


def _scenario(tmp_path: Path, primary: str = ITM, extra: str = "") -> Path:
    return write_link_scenario(
        tmp_path,
        circular_orbit(GCS[0], GCS[1], GCS[2] + 1000.0, 2000.0, 60.0),
        sample_times_ns(0, 100_000_000, 101),
        scenario_keys="  gap_limit: 0.5 s\n  analysis_step: 1 s\n",
        environment=_environment(tmp_path),
        primary=primary,
        link_extra=extra,
    )


def col(out: object, name: str) -> np.ndarray:
    return np.asarray(out.table.column(name).values)  # type: ignore[attr-defined]


@pytest.mark.construct
@pytest.mark.req("CONV-10.4-10")
def test_itm_gets_heights_above_ground_and_the_profile_above_sea_level(tmp_path: Path) -> None:
    # gcs: 215 m ellipsoidal - 200 m ground = 15 m above ground. The aircraft: its
    # ellipsoidal height - 200 m. The profile is flat at 180 m above sea level, so ITM's
    # result is that of a flat PFL at 180 m: on a flat profile the least-squares fit is the
    # terrain itself and delta_h = 0 at any spacing, so the number of points does not
    # matter (checked here with 41 and 401).
    out = compute_run(load_scenario(_scenario(tmp_path)), strict=False)
    ok = np.isfinite(col(out, "model_loss_db"))
    assert np.count_nonzero(ok) >= 9
    # float32 DEM: 180 m is exact in float32, the geoid N = 20 m exact in the grid.
    assert np.allclose(col(out, "model_tx_height_m")[ok], 15.0, atol=1e-6)
    motion = circular_orbit(GCS[0], GCS[1], GCS[2] + 1000.0, 2000.0, 60.0)
    t = col(out, "time_s")
    for k in np.flatnonzero(ok):
        lat, lon, h = ecef_to_geodetic(motion.position(np.array([t[k]]))[0])
        assert col(out, "model_rx_height_m")[k] == pytest.approx(float(h) - 200.0, abs=1e-6)
        d_m = float(geodesic_inverse(math.radians(GCS[0]), math.radians(GCS[1]),
                                     float(lat), float(lon)).distance_m)  # fmt: skip
        for points in (41, 401):
            pfl = [points - 1.0, d_m / (points - 1), *([DEM_MSL_M] * points)]
            # Defaults (decision 0021): continental temperate (5), N_0 301, horizontal (0),
            # epsilon 15, sigma 0.005, mdvar 13, 50/50/50.
            expected = call_itm_p2p(
                15.0, float(h) - 200.0, pfl, 5, 301.0, 1350.0, 0, 15.0, 0.005, 13,
                50.0, 50.0, 50.0,
            ).a_db  # fmt: skip
            # 1e-6 dB: positions pass through text and ECEF (as the Stage 7 P.528 test).
            assert col(out, "model_loss_db")[k] == pytest.approx(expected, abs=1e-6)
        # The profile's datum is not observable on this short line-of-sight path (the loss
        # does not depend on N_s there); test_itm_plugin.py checks it on a 10 km path.
    assert set(col(out, "propagation_mode")[ok]) == {"line_of_sight"}


@pytest.mark.e2e
@pytest.mark.req("CONV-10.4-11")
def test_the_manifest_records_each_default_and_its_source(tmp_path: Path) -> None:
    out = compute_run(load_scenario(_scenario(tmp_path)), strict=False)
    record = out.manifest["links"][0]["propagation"]["primary"]  # type: ignore[index]
    assert record["model"] == "ntia_itm"
    assert "NTIA/ITS ITM reference implementation, release v1.4" in record["implementation"]
    assert record["height_reference"] == "above_ground"
    assert record["time_percent"] == 50.0
    assert record["climate"] == "continental_temperate"
    assert record["surface_refractivity"] == 301.0
    assert record["polarisation"] == "horizontal"
    assert set(record["defaults_used"]) == set(DEFAULTS)
    for key, source in record["defaults_used"].items():
        assert source == DEFAULTS[key].source


@pytest.mark.e2e
def test_given_keys_replace_the_defaults(tmp_path: Path) -> None:
    primary = (
        "{model: ntia_itm, msl_datum: EGM96, climate: desert, surface_refractivity: 280,\n"
        "                polarisation: vertical, location_percent: 10}"
    )
    out = compute_run(load_scenario(_scenario(tmp_path, primary)), strict=False)
    record = out.manifest["links"][0]["propagation"]["primary"]  # type: ignore[index]
    assert record["climate"] == "desert"
    assert record["surface_refractivity"] == 280.0
    assert record["polarisation"] == "vertical"
    assert record["location_percent"] == 10.0
    assert set(record["defaults_used"]) == set(DEFAULTS) - {
        "climate", "surface_refractivity", "polarisation", "location_percent",
    }  # fmt: skip


@pytest.mark.unit
@pytest.mark.req("CONV-10.3-03")
@pytest.mark.parametrize(
    ("primary", "extra", "message"),
    [
        (
            ITM,
            "      additional:\n"
            "        - {model: itu_p526_obstacles, polarisation: vertical, msl_datum: EGM96,\n"
            "           ground_permittivity: 15, ground_conductivity: 5 mS/m}\n",
            "cannot be combined with primary 'ntia_itm'",
        ),
        ("{model: ntia_itm}", "", "msl_datum"),
        (P528_WITH_CLIMATE, "", "climate"),
        ("{model: ntia_itm, msl_datum: EGM96, surface_refractivity: 249}", "", "250 and 400"),
        ("{model: ntia_itm, msl_datum: EGM96, location_percent: 100}", "", "location_percent"),
        ("{model: ntia_itm, msl_datum: EGM96, climate: polar}", "", "climate"),
    ],
)
def test_itm_selections_are_checked_at_load(
    tmp_path: Path, primary: str, extra: str, message: str
) -> None:
    with pytest.raises(ScenarioError, match=message):
        load_scenario(_scenario(tmp_path, primary, extra))


@pytest.mark.unit
@pytest.mark.req("CONV-10.4-10")
def test_itm_profiles_are_equally_spaced(tmp_path: Path) -> None:
    # Decision 0021: ITM's PFL format has one spacing, so its profile leaves out the
    # grid-crossing points that the default profile adds (decision 0019). A diagonal path
    # crosses the DEM's lines of pixel centres between the regular points.
    from link_lyrebird.terrain import open_terrain

    scenario = load_scenario(_scenario(tmp_path))
    env = scenario.document.environment
    terrain = open_terrain(env, env.geoid_grids)
    a = (math.radians(-29.95), math.radians(139.95))
    b = (math.radians(-30.04), math.radians(140.13))
    default = terrain.profile(*a, *b)
    equal = terrain.profile(*a, *b, equal_spacing=True)
    spacing = equal.length_m / (equal.distance_m.size - 1)
    assert np.allclose(np.diff(equal.distance_m), spacing, rtol=0.0, atol=1e-6)
    assert default.distance_m.size > equal.distance_m.size
    assert not np.allclose(np.diff(default.distance_m), np.diff(default.distance_m)[0])
    assert equal.length_m == pytest.approx(default.length_m, abs=1e-6)
