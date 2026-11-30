"""Terrain in the run pipeline (PLAN.md Stage 8; decisions 0011, 0017, 0019).

Scenarios: the ground station ``gcs`` at 30 S 140 E, 215 m above the WGS 84
ellipsoid, and an aircraft logged at 10 Hz; a synthetic DEM around them and a
synthetic geoid with N = 20 m everywhere (a constant, reproduced exactly by
bilinear interpolation), so a height above mean sea level is the ellipsoidal
height minus 20 m. Expected P.528 values come from the reference
implementation called directly with the heights worked out here.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import write_gtx
from synthetic.logs import circular_orbit, sample_times_ns, straight_line
from synthetic.scenarios import GCS, write_link_scenario
from synthetic.terrain import Box, flat, ridge, write_geographic_dem

from link_lyrebird.geometry import ecef_to_geodetic, geodesic_inverse
from link_lyrebird.geometry.profile import Profile
from link_lyrebird.pipeline import compute_run
from link_lyrebird.propagation.model import Envelope, ModelResult, Parameters, PathInputs
from link_lyrebird.propagation.p528 import call_p528
from link_lyrebird.propagation.registry import registered
from link_lyrebird.scenario import load_scenario

N_M = 20.0
TENTH_NS = 100_000_000
P528 = "{model: itu_p528, polarisation: vertical, msl_datum: EGM96}"
P526 = (
    "      additional:\n"
    "        - {model: itu_p526_obstacles, polarisation: vertical, msl_datum: EGM96,\n"
    "           ground_permittivity: 15, ground_conductivity: 5 mS/m}\n"
)


def _environment(tmp_path: Path, fn, datum: str = "EGM96", holes=()) -> str:  # type: ignore[no-untyped-def]
    write_gtx(tmp_path / "geoid.gtx", -31.0, 139.0, 0.5, 5, 5, lambda la, lo: la * 0.0 + N_M)
    write_geographic_dem(
        tmp_path / "dem.tif", fn, west_deg=139.94, north_deg=-29.94, step_deg=0.0005,
        columns=440, rows=240, holes=holes,
    )  # fmt: skip
    return (
        "environment:\n"
        f"  dem: {{path: dem.tif, vertical_datum: {datum}, kind: DTM}}\n"
        "  geoid_grids: {EGM96: geoid.gtx}\n"
    )


def _orbit_scenario(tmp_path: Path, fn, extra: str = P526, keys: str | None = None, holes=()):  # type: ignore[no-untyped-def]
    return write_link_scenario(
        tmp_path,
        circular_orbit(GCS[0], GCS[1], GCS[2] + 1000.0, 2000.0, 60.0),
        sample_times_ns(0, TENTH_NS, 101),
        scenario_keys=keys if keys is not None else "  gap_limit: 0.5 s\n  analysis_step: 1 s\n",
        environment=_environment(tmp_path, fn, holes=holes),
        primary=P528,
        link_extra=extra,
    )


def col(out: object, name: str) -> np.ndarray:
    return np.asarray(out.table.column(name).values)  # type: ignore[attr-defined]


@pytest.mark.construct
@pytest.mark.req("CONV-10.4-08")
def test_zero_metre_dem_gives_exactly_the_p528_result(tmp_path: Path) -> None:
    # PLAN.md Stage 8: a DEM that is 0 m everywhere (0 m above mean sea level, datum EGM96)
    # gives a composite result equal to P.528. The profile is the reference profile, so the
    # excess is 0; the fitted surface is 0 m, so P.528 gets the heights above sea level:
    # gcs 215 - 20 = 195 m, the aircraft its ellipsoidal height - 20 m.
    out = compute_run(load_scenario(_orbit_scenario(tmp_path, flat(0.0))), strict=True)
    ok = np.isfinite(col(out, "model_loss_db"))
    assert np.count_nonzero(ok) >= 9
    motion = circular_orbit(GCS[0], GCS[1], GCS[2] + 1000.0, 2000.0, 60.0)
    t = col(out, "time_s")
    for k in np.flatnonzero(ok):
        lat, lon, h = ecef_to_geodetic(motion.position(np.array([t[k]]))[0])
        d_km = float(geodesic_inverse(math.radians(GCS[0]), math.radians(GCS[1]),
                                      float(lat), float(lon)).distance_m) / 1000.0  # fmt: skip
        expected = call_p528(d_km, GCS[2] - N_M, float(h) - N_M, 1350.0, 1, 50.0).a_db
        # 1e-6 dB, as the Stage 7 P.528 pipeline test (positions through text and ECEF).
        assert col(out, "model_loss_db")[k] == pytest.approx(expected, abs=1e-6)
        assert col(out, "additive_loss_db")[k] == pytest.approx(0.0, abs=1e-9)
    flags = out.table.column("flags").values
    assert all(
        "itu_p526_obstacles_composite" in f for f, good in zip(flags, ok, strict=True) if good
    )


@pytest.mark.construct
def test_p528_gets_heights_above_the_fitted_surface_in_a_run(tmp_path: Path) -> None:
    # A flat DEM at 180 m above sea level: gcs is 215 - 20 = 195 m above sea level, so 15 m
    # above the ground; the aircraft is (its ellipsoidal height - 20) - 180 m above it.
    out = compute_run(load_scenario(_orbit_scenario(tmp_path, flat(180.0))), strict=True)
    ok = np.isfinite(col(out, "model_loss_db"))
    assert np.allclose(col(out, "model_tx_height_m")[ok], 15.0, atol=1e-3)  # float32 DEM
    assert np.allclose(col(out, "model_rx_height_m")[ok], 215.0 + 1000.0 - 20.0 - 180.0,
                       atol=0.5)  # fmt: skip  # the orbit's height varies by < 0.5 m (Earth curve)


class Spy:
    """An additive model that records the profiles it is given (CONV-7.2-03)."""

    kind = "additive"
    needs_profile = True
    height_reference = "ellipsoidal"
    slow = True
    allowed_primaries = frozenset({"itu_p528"})
    standard = "test spy"
    envelope = Envelope(source="test")
    parameters = Parameters()

    def __init__(self, model_id: str, handles_curvature: bool) -> None:
        self.id = model_id
        self.handles_curvature = handles_curvature
        self.seen: list[Profile] = []

    @property
    def implementation(self) -> str:
        return "spy"

    def evaluate(self, path: PathInputs) -> ModelResult:
        assert path.profile is not None
        self.seen.append(path.profile)
        return ModelResult(0.0)


@pytest.mark.unit
@pytest.mark.req("CONV-7.2-03")
def test_a_model_that_handles_curvature_receives_the_raw_profile(tmp_path: Path) -> None:
    # PLAN.md Stage 8, asserted by a spy plugin. A flat DEM at 100 m above the ellipsoid
    # (datum WGS84_ellipsoid): the raw profile is 100 m at every point. A model that does
    # not handle curvature gets 100 m + d_i (d - d_i) / (2 a_e) instead.
    raw_spy, curved_spy = Spy("spy_raw", True), Spy("spy_curved", False)
    extra = "      additional: [{model: spy_raw}, {model: spy_curved}]\n"
    with registered(raw_spy), registered(curved_spy):  # type: ignore[arg-type]
        path = write_link_scenario(
            tmp_path,
            circular_orbit(GCS[0], GCS[1], GCS[2] + 1000.0, 2000.0, 60.0),
            sample_times_ns(0, TENTH_NS, 31),
            scenario_keys="  gap_limit: 0.5 s\n  analysis_step: 1 s\n",
            environment=_environment(tmp_path, flat(100.0), datum="WGS84_ellipsoid"),
            primary=P528,
            link_extra=extra,
        )
        compute_run(load_scenario(path))
    assert raw_spy.seen and len(raw_spy.seen) == len(curved_spy.seen)
    a_e = 4.0 / 3.0 * 6_371_008.771415
    for raw, curved in zip(raw_spy.seen, curved_spy.seen, strict=True):
        assert np.allclose(raw.height_m, 100.0, atol=1e-4)  # float32 storage
        d = raw.distance_m
        bulge = d * (d[-1] - d) / (2.0 * a_e)
        assert np.max(bulge) > 0.01  # the paths are long enough for the bulge to show
        assert np.allclose(curved.height_m, 100.0 + bulge, atol=1e-4)


@pytest.mark.unit
@pytest.mark.req("CONV-7.1-04")
def test_a_step_whose_profile_crosses_nodata_has_no_result(tmp_path: Path) -> None:
    # A nodata box over the ground station's own pixels: every profile starts in it, so
    # every step is missing terrain: no loss, flagged, never treated as 0 m.
    hole = Box(139.999, 140.001, -30.001, -29.999)
    out = compute_run(load_scenario(_orbit_scenario(tmp_path, flat(0.0), holes=(hole,))))
    assert np.all(np.isnan(col(out, "model_loss_db")))
    assert np.all(np.isnan(col(out, "rx_power_min_dbm")))
    flags = out.table.column("flags").values
    inner = [f for f, n in zip(flags, col(out, "samples"), strict=True) if n == 10]
    assert inner and all("itu_p526_obstacles_terrain_missing" in f for f in inner)


# --------------------------------------------------------------------------
# The terrain analysis step (decision 0011)
# --------------------------------------------------------------------------

RIDGE_LON = 140.0 + 3000.0 / 96_485.0  # 3 km east of gcs (96 485 m per degree of longitude)
START_LON = 140.0 + 8000.0 / 96_485.0


def _ridge_flight(tmp_path: Path, keys: str) -> Path:
    """An aircraft 8 km east of gcs climbing out from behind a 150 m ridge 3 km east of gcs.

    gcs: 215 m above the ellipsoid. Aircraft: starts 20 m above the ellipsoid, flies east at
    20 m/s and climbs at 2 m/s for 60 s. At the start the ray at the ridge is at
    215 - 195 x 3/8 = 141.9 m, below the ridge top plus bulge (150 + 0.9 m): shadowed; by
    the end it is well clear. So the path crosses grazing during the flight. The motion is
    slow enough that a quarter of the default step is still no finer than the 0.1 s fast
    step.
    """
    folder = tmp_path
    return write_link_scenario(
        folder,
        straight_line(GCS[0], START_LON, 20.0, (0.0, 20.0, -2.0)),
        sample_times_ns(0, TENTH_NS, 601),
        scenario_keys=keys,
        environment=_environment(folder, ridge(RIDGE_LON, 0.003, 150.0), datum="WGS84_ellipsoid"),
        primary=P528,
        link_extra=P526,
    )


@pytest.mark.construct
@pytest.mark.req("CONV-11.2-09")
def test_default_terrain_step_converges_against_a_quarter_of_it(tmp_path: Path) -> None:
    # PLAN.md Stage 8 / decision 0011: a reference flight over a synthetic ridge run at the
    # default analysis step and at a quarter of it gives slow terms that agree within 0.5 dB.
    # Each fine step's excess is compared with the excess the coarse run applies to that
    # instant (the coarse step whose window holds it).
    coarse_dir, fine_dir = tmp_path / "coarse", tmp_path / "fine"
    coarse_dir.mkdir()
    fine_dir.mkdir()
    coarse = compute_run(load_scenario(_ridge_flight(coarse_dir, "  gap_limit: 0.5 s\n")))
    timeline = coarse.manifest["timeline"]
    assert isinstance(timeline, dict)
    step = float(timeline["analysis_step_s"])
    assert "terrain limit" in str(timeline["analysis_step_source"])
    limit = timeline["terrain_step_limit"]
    assert isinstance(limit, dict) and limit["limit_s"] >= step
    assert step >= 0.4  # a quarter must still be no finer than the 0.1 s fast step
    quarter = step / 4.0
    fine = compute_run(load_scenario(
        _ridge_flight(fine_dir, f"  gap_limit: 0.5 s\n  analysis_step: {quarter!r} s\n")
    ))  # fmt: skip
    t_c, e_c = col(coarse, "time_s"), col(coarse, "model_excess_db")
    t_f, e_f = col(fine, "time_s"), col(fine, "model_excess_db")
    compared = 0
    worst = 0.0
    for t, e in zip(t_f, e_f, strict=True):
        k = int(np.floor(t / step + 0.5))  # window [T_k - s/2, T_k + s/2)
        match = np.flatnonzero(np.isclose(t_c, k * step, atol=1e-9))
        if match.size == 0 or not (np.isfinite(e) and np.isfinite(e_c[match[0]])):
            continue
        compared += 1
        worst = max(worst, abs(e - e_c[match[0]]))
    assert compared > 50
    # Over the flight the excess must actually change, or the test proves nothing.
    assert np.nanmax(e_f) - np.nanmin(e_f) > 5.0
    print(f"terrain step {step} s, quarter {quarter} s, largest difference {worst:.3f} dB")
    assert worst <= 0.5, worst


@pytest.mark.unit
def test_manifest_records_terrain_inputs_and_gdal(tmp_path: Path) -> None:
    out = compute_run(load_scenario(_orbit_scenario(tmp_path, flat(0.0))))
    roles = {i["role"] for i in out.manifest["inputs"]}  # type: ignore[index, union-attr]
    assert "dem" in roles
    terrain = out.manifest["terrain"]
    assert isinstance(terrain, dict)
    assert terrain["k_factor"] == pytest.approx(4.0 / 3.0)
    assert terrain["dem"]["vertical_datum"] == "EGM96"
    software = out.manifest["software"]
    assert isinstance(software, dict) and "rasterio_gdal" in software
    json.dumps(out.manifest)  # serialisable
