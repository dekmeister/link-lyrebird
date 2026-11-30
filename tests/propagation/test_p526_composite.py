"""The itu_p526_obstacles composite term over real profiles (decision 0017; PLAN.md Stage 8).

Oracles: the section 4.5.1 hand calculation in tests/propagation/test_p526.py
(29.413461 dB for the 60 m ridge), the identity of two profiles built to be
the same, and the definition A_terrain = max(L_actual - L_reference, 0).
"""

import math
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from synthetic.geoid import write_gtx
from synthetic.terrain import (
    Building,
    flat,
    plateau,
    ridge,
    write_buildings_gpkg,
    write_geographic_dem,
)

from link_lyrebird.geometry.clearance import effective_radius_m
from link_lyrebird.geometry.datum import GeoidGrid
from link_lyrebird.geometry.geodesic import geodesic_direct, geodesic_inverse
from link_lyrebird.geometry.profile import Profile, extract_profile
from link_lyrebird.ingest.buildings import open_buildings
from link_lyrebird.ingest.dem import open_dem
from link_lyrebird.propagation.model import PathInputs
from link_lyrebird.propagation.p526 import P526Obstacles, bullington
from link_lyrebird.propagation.p528 import call_p528

A_E = effective_radius_m(4.0 / 3.0)
MODEL = P526Obstacles()
LAT0, LON0 = -30.0, 140.0


def _inputs(profile: Profile, hts: float, hrs: float, f_hz: float = 1e9) -> PathInputs:
    return PathInputs(
        frequency_hz=f_hz,
        range_m=profile.length_m,
        distance_m=profile.length_m,
        heights_m=(hts, hrs),
        polarisation="vertical",
        ground_permittivity=15.0,
        ground_conductivity_s_per_m=0.005,
        profile=profile,
        effective_radius_m=A_E,
    )


def _flat_profile(heights: np.ndarray, length_m: float) -> Profile:
    n = heights.size
    d = np.linspace(0.0, length_m, n)
    zero = np.zeros(n)
    return Profile(d, zero, zero, heights, heights.copy(), np.zeros(n, dtype=bool), zero, "MSL")


def _ends(half_m: float) -> tuple[float, float, float, float]:
    """Two points half_m east and west of (LAT0, LON0) on one geodesic through it."""
    lat, lon = math.radians(LAT0), math.radians(LON0)
    lat_e, lon_e, _ = geodesic_direct(lat, lon, math.pi / 2, half_m)
    lat_w, lon_w, _ = geodesic_direct(lat, lon, -math.pi / 2, half_m)
    return float(lat_w), float(lon_w), float(lat_e), float(lon_e)


@pytest.mark.construct
def test_single_synthetic_ridge_gives_the_hand_calculated_bullington_loss(tmp_path: Path) -> None:
    # PLAN.md Stage 8: a single synthetic ridge of known height between two antennas gives
    # the loss computed by hand following P.526-16 eqs 49 to 57 (29.413461 dB, worked in
    # tests/propagation/test_p526.py: 60 m crest at 5 km of 10 km, antennas 20 m, 1 GHz).
    # The DEM ridge's crest and feet lie on pixel centres (crest at 140.0, half width 25
    # pixels of 0.0002 deg), so bilinear sampling reproduces the triangle exactly; the
    # path's two ends are 5 km either side of the crest on one geodesic, and 1 001 points
    # put one exactly on the crest.
    step = 0.0002
    dem_path = write_geographic_dem(
        tmp_path / "ridge.tif", ridge(LON0, 25 * step, 60.0), west_deg=LON0 - 400.5 * step,
        north_deg=LAT0 + 50 * step, step_deg=step, columns=802, rows=100,
    )  # fmt: skip
    dem = open_dem(dem_path, "WGS84_ellipsoid", "DTM", {})
    lat1, lon1, lat2, lon2 = _ends(5_000.0)
    d = float(geodesic_inverse(lat1, lon1, lat2, lon2).distance_m)
    assert d == pytest.approx(10_000.0, abs=1e-6)
    profile = extract_profile(lat1, lon1, lat2, lon2, dem.ellipsoidal_height_m, d / 999.5)
    assert profile.distance_m.size == 1001
    assert profile.height_m[500] == pytest.approx(60.0, abs=1e-4)  # float32 storage
    result = bullington(profile.distance_m, profile.height_m, 20.0, 20.0, A_E, 1e9)
    assert result.loss_db == pytest.approx(29.413461, abs=1e-4)


@pytest.mark.property
@settings(max_examples=200, deadline=None)
@given(
    heights=st.lists(st.floats(0.0, 400.0), min_size=3, max_size=40),
    length_km=st.floats(1.0, 200.0),
    hts=st.floats(2.0, 500.0),
    hrs=st.floats(2.0, 12_000.0),
    f_mhz=st.floats(30.0, 20_000.0),
)
def test_terrain_excess_is_never_negative(
    heights: list[float], length_km: float, hts: float, hrs: float, f_mhz: float
) -> None:
    # Decision 0017: A_terrain = max(L_actual - L_reference, 0) >= 0 for any profile. The
    # antenna heights are above sea level and at least 2 m above the end points' terrain.
    h = np.asarray(heights)
    h[0] = min(h[0], hts - 2.0)
    h[-1] = min(h[-1], hrs - 2.0)
    h = np.maximum(h, 0.0)
    result = MODEL.evaluate(_inputs(_flat_profile(h, length_km * 1000.0), hts, hrs, f_mhz * 1e6))
    assert result.loss_db >= 0.0
    assert "composite" in result.flags


@pytest.mark.construct
def test_zero_profile_adds_exactly_nothing() -> None:
    # The actual and sea-level reference profiles are identical, so the excess is 0 exactly.
    profile = _flat_profile(np.zeros(201), 80_000.0)
    result = MODEL.evaluate(_inputs(profile, 30.0, 3_000.0))
    assert result.loss_db == 0.0


@pytest.mark.construct
def test_path_clear_of_0_6_fresnel_adds_zero() -> None:
    # A 40 m hill at mid-path of 10 km with both antennas at 100 m: clearance = 100 - 40 -
    # 1.47 (bulge) = 58.5 m against F1 = 27.4 m at 1 GHz, so 2.1 F1, clear of 0.6 F1. Eq. 51
    # gives nu = -58.5 x 0.0517 = -3.0 < -0.78, so L_uc = 0 (eq. 52) and the excess is 0.
    h = np.zeros(101)
    h[50] = 40.0
    result = MODEL.evaluate(_inputs(_flat_profile(h, 10_000.0), 100.0, 100.0))
    assert result.loss_db == 0.0
    assert "obstructed" not in result.flags
    # Raise the hill to 75 m: clearance 23.5 m = 0.86 F1 -- still clear of 0.6 F1;
    # 90 m leaves 8.5 m = 0.31 F1: obstructed, and the excess is positive.
    h[50] = 90.0
    blocked = MODEL.evaluate(_inputs(_flat_profile(h, 10_000.0), 100.0, 100.0))
    assert "obstructed" in blocked.flags and blocked.loss_db > 0.0


@pytest.mark.unit
@pytest.mark.req("CONV-7.1-04")
def test_incomplete_profile_gives_no_result_not_zero() -> None:
    h = np.zeros(11)
    h[4] = math.nan
    result = MODEL.evaluate(_inputs(_flat_profile(h, 5_000.0), 30.0, 30.0))
    assert math.isnan(result.loss_db)
    assert "terrain_missing" in result.flags


@pytest.mark.construct
@pytest.mark.req("CONV-7.4-03")
def test_building_on_a_clear_path_equals_a_ridge_of_the_same_height_and_place(
    tmp_path: Path,
) -> None:
    # A 60 m building across the path, footprint 140.0 +/- 0.001 deg, on a 0 m DTM, against
    # a 0 m DEM holding a 60 m block whose top pixels' centres run from 139.999 to 140.001:
    # bilinear sampling gives exactly 60 m between those centres (the footprint) and ramps
    # down over the next pixel. The ramp points are lower and nearer the edge than the
    # block's edge points, so they are never the steepest (eqs 49, 51, 53), and on this short
    # path the smooth-surface term max(L_sph - L_bs, 0) is 0 for both (eq. 66). The two
    # losses are therefore equal; 1e-9 dB allows for arithmetic only.
    step = 0.0005
    west = 139.94 - step / 2  # pixel centres at 139.94 + c x 0.0005; 139.999 is c = 118
    # The block's top pixels are those whose centres lie between 139.999 and 140.001; its
    # bounds sit between centres so float rounding cannot move a pixel in or out.
    block = plateau(139.99875, 140.00125, -30.1, -29.9, 60.0)
    grid = write_gtx(tmp_path / "n0.gtx", -31.0, 139.0, 0.5, 5, 5, lambda la, lo: la * 0.0)
    geoid = GeoidGrid(grid, "MSL")
    kw = dict(west_deg=west, north_deg=-29.95, step_deg=step, columns=241, rows=201)
    ridge_dem = open_dem(write_geographic_dem(tmp_path / "block.tif", block, **kw),
                         "WGS84_ellipsoid", "DTM", {})  # fmt: skip
    bare = open_dem(write_geographic_dem(tmp_path / "bare.tif", flat(0.0), **kw),
                    "WGS84_ellipsoid", "DTM", {})  # fmt: skip
    gpkg = write_buildings_gpkg(
        tmp_path / "b.gpkg", [Building(139.999, 140.001, -30.1, -29.9, 60.0)]
    )
    buildings = open_buildings(gpkg, "height_m", "above_ground", None, "add", {})
    lat1, lon1, lat2, lon2 = _ends(5_000.0)
    spacing = 10_000.0 / 503.3  # an odd spacing, so no profile point is on a footprint edge
    with_ridge = extract_profile(lat1, lon1, lat2, lon2, ridge_dem.ellipsoidal_height_m, spacing)
    with_building = extract_profile(
        lat1, lon1, lat2, lon2, bare.ellipsoidal_height_m, spacing, buildings.merge
    )
    inside = with_building.building
    assert inside.any()
    assert np.allclose(with_ridge.height_m[inside], 60.0, atol=1e-4)
    a = MODEL.evaluate(_inputs(with_ridge.with_geoid(geoid), 20.0, 20.0))
    b = MODEL.evaluate(_inputs(with_building.with_geoid(geoid), 20.0, 20.0))
    assert a.loss_db > 10.0  # the 60 m obstacle blocks the 20 m antennas
    assert b.loss_db == pytest.approx(a.loss_db, abs=1e-9)


# --------------------------------------------------------------------------
# Decision 0017, limit 2: a terminal on high ground
# --------------------------------------------------------------------------

PLATEAU_M = (200.0, 500.0, 1000.0)
GROUND_ANTENNA_M = (2.0, 15.0, 50.0)
AIRCRAFT_AGL_M = (100.0, 300.0, 1000.0, 3000.0)
DISTANCES_KM = (5.0, 20.0, 50.0, 100.0, 200.0, 400.0)
FREQUENCIES_MHZ = (400.0, 1350.0, 5000.0)


def plateau_comparison() -> list[dict[str, float]]:
    """Total composite loss over a flat plateau minus the same over flat sea level.

    Both cases have the same antenna heights above the ground beneath them, so a
    method that handled high ground perfectly would give the same total. Case A:
    plateau of height P (every profile point P m above sea level), antennas at
    P + h_g and P + h_a above sea level; P.528 gets those heights (decision 0014)
    and P.526 adds max(L(plateau) - L(sea level), 0). Case B: everything at sea
    level, P.528 gets h_g and h_a, and the excess is 0.
    """
    rows = []
    for f in FREQUENCIES_MHZ:
        for p in PLATEAU_M:
            for hg in GROUND_ANTENNA_M:
                for ha in AIRCRAFT_AGL_M:
                    for dk in DISTANCES_KM:
                        n = max(3, int(dk * 1000 / 100) + 1)  # 100 m spacing
                        a_prof = _flat_profile(np.full(n, p), dk * 1000.0)
                        excess = MODEL.evaluate(_inputs(a_prof, p + hg, p + ha, f * 1e6)).loss_db
                        p528_a = call_p528(dk, p + hg, p + ha, f, 1, 50.0).a_db
                        p528_b = call_p528(dk, hg, ha, f, 1, 50.0).a_db
                        rows.append(
                            {
                                "f_mhz": f, "plateau_m": p, "ground_antenna_agl_m": hg,
                                "aircraft_agl_m": ha, "distance_km": dk,
                                "p528_plateau_db": p528_a, "excess_db": excess,
                                "p528_sea_db": p528_b,
                                "difference_db": (p528_a + excess) - p528_b,
                            }
                        )  # fmt: skip
    return rows


@pytest.mark.construct
def test_flat_plateau_against_sea_level_states_the_largest_difference(
    record_property: Callable[[str, object], None],
) -> None:
    # PLAN.md Stage 8 / decision 0017 limit 2: the comparison is made and its largest
    # difference stated; the owner decides from it which heights P.528 should receive.
    rows = plateau_comparison()
    diffs = np.array([r["difference_db"] for r in rows])
    assert np.all(np.isfinite(diffs))
    worst = rows[int(np.argmax(np.abs(diffs)))]
    record_property("plateau_largest_difference_db", float(worst["difference_db"]))
    record_property("plateau_largest_difference_case", repr(worst))
    print(
        f"plateau comparison: largest |difference| {abs(worst['difference_db']):.2f} dB at {worst}"
    )
