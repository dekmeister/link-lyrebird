"""Line of sight and Fresnel clearance (design doc 7.3; PLAN.md Stage 8).

Hand values: F1 = sqrt(lambda d1 d2 / (d1 + d2)) (design doc 7.3; ITU-R
P.526-16 eq. 2), lambda = c / f with c = 299 792 458 m/s; the radio horizon
over smooth ground is sqrt(2 a_e h) with a_e = k R1 and R1 = (2a + b) / 3 for
WGS 84 (a = 6 378 137 m, b = 6 356 752.314 m): R1 = 6 371 008.771 m.
"""

import math
from pathlib import Path

import numpy as np
import pytest
from synthetic.terrain import flat, write_geographic_dem

from link_lyrebird.geometry.clearance import (
    clearance,
    effective_radius_m,
    first_fresnel_radius_m,
    radio_horizon_m,
)
from link_lyrebird.geometry.ellipsoid import WGS84
from link_lyrebird.geometry.geodesic import geodesic_direct
from link_lyrebird.geometry.profile import extract_profile
from link_lyrebird.ingest.dem import open_dem


@pytest.mark.unit
def test_mean_radius_is_r1_of_wgs84() -> None:
    # R1 = (2 x 6 378 137 + 6 356 752.314245) / 3 = 6 371 008.771 m.
    assert WGS84.mean_radius_m == pytest.approx(6_371_008.771, abs=1e-3)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("frequency_hz", "d1_m", "d2_m", "expected_m"),
    [
        # lambda = 0.299792458 m; 0.299792458 x 5 000 x 5 000 / 10 000 = 749.4811; sqrt = 27.37665
        (1e9, 5_000.0, 5_000.0, 27.37665),
        # lambda = 0.1249135 m; x 1 000 x 9 000 / 10 000 = 112.42217; sqrt = 10.60293
        (2.4e9, 1_000.0, 9_000.0, 10.60293),
        # lambda = 1.998616 m; x 20 000 x 30 000 / 50 000 = 23 983.397; sqrt = 154.86574
        (150e6, 20_000.0, 30_000.0, 154.86574),
    ],
)
def test_first_fresnel_radius_hand_cases(
    frequency_hz: float, d1_m: float, d2_m: float, expected_m: float
) -> None:
    # Tolerance 1e-5 m: the hand values are rounded to five decimals.
    assert float(first_fresnel_radius_m(frequency_hz, d1_m, d2_m)) == pytest.approx(
        expected_m, abs=1e-5
    )


@pytest.mark.unit
def test_fresnel_radius_swapping_the_ends_and_the_frequency_matters() -> None:
    # Symmetric in d1 and d2; scales as 1 / sqrt(f): 4x the frequency halves it.
    a = first_fresnel_radius_m(1e9, 2_000.0, 8_000.0)
    assert float(a) == pytest.approx(float(first_fresnel_radius_m(1e9, 8_000.0, 2_000.0)))
    assert float(first_fresnel_radius_m(4e9, 2_000.0, 8_000.0)) == pytest.approx(float(a) / 2)


@pytest.mark.construct
@pytest.mark.req("CONV-7.3-01")
def test_radio_horizon_over_smooth_ground_and_line_of_sight_flips_there(tmp_path: Path) -> None:
    # PLAN.md Stage 8: horizon with k = 4/3 and a 100 m antenna is 41.2 km (0.1 km).
    # a_e = 4/3 x 6 371 008.771 = 8 494 678.36 m; sqrt(2 x 8 494 678.36 x 100) = 41 218.1 m.
    a_e = effective_radius_m(4.0 / 3.0)
    horizon = radio_horizon_m(100.0, a_e)
    assert horizon / 1000.0 == pytest.approx(41.2, abs=0.1)
    # Smooth ground: a DEM at 0 m above the ellipsoid, 0.001 deg pixels (96 m east-west).
    dem = open_dem(
        write_geographic_dem(
            tmp_path / "sea.tif",
            flat(0.0),
            west_deg=139.9,
            north_deg=-29.9,
            step_deg=0.001,
            columns=700,
            rows=200,
        ),
        "WGS84_ellipsoid",
        "DTM",
        {},
    )
    lat0, lon0 = math.radians(-30.0), math.radians(139.95)

    def los(distance_m: float, k: float) -> bool:
        lat2, lon2, _ = geodesic_direct(lat0, lon0, math.pi / 2, distance_m)
        p = extract_profile(
            lat0, lon0, float(lat2), float(lon2), dem.ellipsoidal_height_m, dem.spacing_m(lat0)
        )
        assert p.complete
        # 100 m antenna at the transmit end, receiver on the ground at the far end.
        return clearance(
            p.distance_m, p.height_m, 100.0, 0.0, 1e9, effective_radius_m(k)
        ).line_of_sight

    assert los(41_100.0, 4.0 / 3.0)
    assert not los(41_300.0, 4.0 / 3.0)
    # k is configurable: with k = 1 the horizon is sqrt(2 x 6 371 008.8 x 100) = 35.70 km,
    # so 41.1 km is beyond it. A test that ignored k would still say line of sight.
    assert not los(41_100.0, 1.0)
    assert los(35_600.0, 1.0)


@pytest.mark.unit
@pytest.mark.req("CONV-7.3-02")
@pytest.mark.req("CONV-7.3-03")
def test_clearance_fraction_at_the_worst_obstacle() -> None:
    # 10 km path at 1 GHz, both antennas 30 m, a_e so large that the bulge is negligible
    # (1e15 m: bulge 1.25e-8 m at mid-path). A 20 m mast at 5 km leaves 10 m clearance.
    # F1 at mid-path = sqrt(0.299792458 x 5 000 x 5 000 / 10 000) = 27.37665 m;
    # fraction = 10 / 27.37665 = 0.36528 -> obstructed (below 0.6), but line of sight.
    d = np.linspace(0.0, 10_000.0, 11)
    h = np.zeros(11)
    h[5] = 20.0
    c = clearance(d, h, 30.0, 30.0, 1e9, 1e15)
    assert c.line_of_sight
    assert c.worst_distance_m == 5_000.0
    assert c.worst_clearance_m == pytest.approx(10.0, abs=1e-6)
    assert c.worst_fraction == pytest.approx(10.0 / 27.37665, abs=1e-6)
    assert c.obstructed
    # A 10 m mast leaves 20 m: 20 / 27.37665 = 0.7306, clear of 0.6 F1.
    h[5] = 10.0
    assert not clearance(d, h, 30.0, 30.0, 1e9, 1e15).obstructed
    # A 31 m mast blocks the ray: not line of sight, negative fraction.
    h[5] = 31.0
    blocked = clearance(d, h, 30.0, 30.0, 1e9, 1e15)
    assert not blocked.line_of_sight and blocked.worst_fraction < 0


@pytest.mark.unit
def test_worst_obstacle_is_by_fraction_not_by_height() -> None:
    # Two obstacles with equal 10 m clearance: near the end F1 is smaller, so the fraction
    # is larger there; the mid-path one is worse. At 1 km: F1 = sqrt(0.2998 x 1 000 x 9 000
    # / 10 000) = 16.43 m -> 0.609; at 5 km: 27.38 m -> 0.365. Swapping which one is chosen
    # (by clearance in metres) would report 1 km.
    d = np.linspace(0.0, 10_000.0, 11)
    h = np.zeros(11)
    h[1], h[5] = 20.0, 20.0
    c = clearance(d, h, 30.0, 30.0, 1e9, 1e15)
    assert c.worst_distance_m == 5_000.0
