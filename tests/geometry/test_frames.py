"""Frames: geodetic, ECEF and local NED (Stage 2; design doc section 4.1).

Oracles: mathematical identities (round trip, orthonormality) and closed-form
geometry. On a sphere, and along the equator of any ellipsoid, the drop of a
point at the same height is exact: the elevation from one point to the other
is minus half the central angle, and the range is the chord 2 R sin(angle/2).
"""

import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pyproj import Geod

from link_lyrebird.geometry.ellipsoid import WGS84, Ellipsoid
from link_lyrebird.geometry.frames import (
    ecef_to_geodetic,
    ecef_to_ned_matrix,
    ecef_vector_to_ned,
    geodetic_to_ecef,
    ned_vector_to_ecef,
    range_azimuth_elevation,
    wrap_two_pi,
)

SPHERE = Ellipsoid(name="sphere", a_m=6371000.0, f=0.0)

# Round-trip tolerance (decision 0008). PLAN.md asked for 1e-9 m, but one unit
# in the last place of an ECEF coordinate at the Earth's radius is 9.3e-10 m:
# the float64 forward conversion alone is up to 2.7e-9 m from the exact value,
# and even correctly rounded ECEF converts back to within only 3e-9 m
# (measured over 2e6 points against 80-bit arithmetic). 1e-8 m is about ten
# units in the last place; it is far below anything that matters for a radio
# link (the shortest wavelength in scope is 7.5 cm).
ROUND_TRIP_TOL_M = 1e-8


def _angle_error(a: float, b: float) -> float:
    """Smallest difference between two angles, radians (2 pi - x is close to 0)."""
    return abs(math.remainder(float(a) - float(b), 2 * math.pi))


def _displacement_m(
    lat_a: np.ndarray, lon_a: np.ndarray, h_a: np.ndarray,
    lat_b: np.ndarray, lon_b: np.ndarray, h_b: np.ndarray,
) -> np.ndarray:  # fmt: skip
    """Distance in metres between two nearby geodetic points, using local radii."""
    s = np.sin(lat_a)
    n = WGS84.a_m / np.sqrt(1 - WGS84.e2 * s * s)
    m = WGS84.a_m * (1 - WGS84.e2) / (1 - WGS84.e2 * s * s) ** 1.5
    dlon = np.angle(np.exp(1j * (lon_b - lon_a)))  # wrapped to (-pi, pi]
    north = (lat_b - lat_a) * (m + h_a)
    east = dlon * (n + h_a) * np.cos(lat_a)
    return np.sqrt(north**2 + east**2 + (h_b - h_a) ** 2)


latitudes = st.one_of(
    st.floats(min_value=-math.pi / 2, max_value=math.pi / 2),
    st.sampled_from([math.pi / 2, -math.pi / 2, 0.0, math.pi / 2 - 1e-12]),
)
longitudes = st.one_of(
    st.floats(min_value=-math.pi, max_value=math.pi),
    st.sampled_from([math.pi, -math.pi, math.nextafter(math.pi, 0.0), 0.0]),
)
heights = st.floats(min_value=-1000.0, max_value=100_000.0)


@pytest.mark.property
@pytest.mark.req("CONV-4-01")
@given(latitudes, longitudes, heights)
def test_geodetic_ecef_round_trip(lat: float, lon: float, h: float) -> None:
    lat2, lon2, h2 = ecef_to_geodetic(geodetic_to_ecef(lat, lon, h))
    error = _displacement_m(np.array(lat), np.array(lon), np.array(h), lat2, lon2, h2)
    assert error <= ROUND_TRIP_TOL_M


@pytest.mark.property
@pytest.mark.req("CONV-4-01")
def test_geodetic_ecef_round_trip_dense(capsys: pytest.CaptureFixture[str]) -> None:
    # 200 000 seeded points (uniform on the sphere of directions), plus the
    # poles and the antimeridian, reported with the largest error seen.
    rng = np.random.default_rng(20261115)
    n = 200_000
    lat = np.arcsin(rng.uniform(-1.0, 1.0, n))
    lon = rng.uniform(-math.pi, math.pi, n)
    h = rng.uniform(-1000.0, 100_000.0, n)
    lat[:100], lat[100:200] = math.pi / 2, -math.pi / 2
    lon[200:300], lon[300:400] = math.pi, -math.pi
    lat2, lon2, h2 = ecef_to_geodetic(geodetic_to_ecef(lat, lon, h))
    error = _displacement_m(lat, lon, h, lat2, lon2, h2)
    with capsys.disabled():
        print(f"\n  geodetic-ECEF round trip: largest error {error.max():.3e} m")
    assert error.max() <= ROUND_TRIP_TOL_M


@pytest.mark.unit
def test_ecef_matches_proj_conversion() -> None:
    # Independent implementation: PROJ's geodetic-to-geocentric conversion.
    from pyproj import Transformer

    to_ecef = Transformer.from_crs("EPSG:4979", "EPSG:4978", always_xy=True)
    lat = np.radians([0.0, 45.0, -30.0, 89.9, -90.0])
    lon = np.radians([0.0, 170.0, 140.0, -45.0, 10.0])
    h = np.array([0.0, 1000.0, 215.0, 30000.0, -500.0])
    x, y, z = to_ecef.transform(np.degrees(lon), np.degrees(lat), h)
    # Both are a few float64 roundings of the same closed form.
    np.testing.assert_allclose(geodetic_to_ecef(lat, lon, h), np.stack([x, y, z], -1), atol=1e-8)


@pytest.mark.unit
def test_ecef_axes_by_hand() -> None:
    a, b = WGS84.a_m, WGS84.b_m
    # (0, 0, 0) lies on +x at distance a; (0, 90 E, 0) on +y; the north pole on +z at b.
    np.testing.assert_allclose(geodetic_to_ecef(0.0, 0.0, 0.0), [a, 0.0, 0.0], atol=1e-9)
    np.testing.assert_allclose(geodetic_to_ecef(0.0, math.pi / 2, 0.0), [0.0, a, 0.0], atol=1e-9)
    np.testing.assert_allclose(geodetic_to_ecef(math.pi / 2, 0.0, 0.0), [0.0, 0.0, b], atol=1e-9)
    np.testing.assert_allclose(
        geodetic_to_ecef(-math.pi / 2, 0.0, 100.0), [0.0, 0.0, -(b + 100.0)], atol=1e-9
    )


@pytest.mark.unit
@pytest.mark.req("CONV-4.1-02")
@pytest.mark.parametrize(
    ("lat_deg", "lon_deg"),
    [(0, 0), (45, 45), (-30, 140), (89.999, -170), (-90, 0), (90, 180), (12.5, -179.999)],
)
def test_ned_matrix_is_a_proper_rotation(lat_deg: float, lon_deg: float) -> None:
    r = ecef_to_ned_matrix(math.radians(lat_deg), math.radians(lon_deg))
    # Orthonormal: R R^T = I; proper: det R = +1 (not a reflection). Entries
    # are sums of products of sines and cosines: a few units in the last place.
    np.testing.assert_allclose(r @ r.T, np.eye(3), atol=1e-15)
    assert np.linalg.det(r) == pytest.approx(1.0, abs=1e-15)


@pytest.mark.property
@pytest.mark.req("CONV-4.1-02")
@given(latitudes, longitudes)
def test_ned_matrix_property(lat: float, lon: float) -> None:
    r = ecef_to_ned_matrix(lat, lon)
    np.testing.assert_allclose(r @ r.T, np.eye(3), atol=1e-15)
    assert abs(np.linalg.det(r) - 1.0) <= 1e-15


@pytest.mark.unit
@pytest.mark.req("CONV-4.1-02")
def test_ned_axes_by_hand() -> None:
    # At (0, 0): north is +z, east is +y, down is -x.
    r = ecef_to_ned_matrix(0.0, 0.0)
    np.testing.assert_allclose(r, [[0, 0, 1], [0, 1, 0], [-1, 0, 0]], atol=1e-16)
    # At (0, 90 E): north is +z, east is -x, down is -y.
    r = ecef_to_ned_matrix(0.0, math.pi / 2)
    np.testing.assert_allclose(r, [[0, 0, 1], [-1, 0, 0], [0, -1, 0]], atol=1e-16)
    # At the north pole with lon 0: north points along -x (toward lon 180), down is -z.
    r = ecef_to_ned_matrix(math.pi / 2, 0.0)
    np.testing.assert_allclose(r, [[-1, 0, 0], [0, 1, 0], [0, 0, -1]], atol=1e-16)
    # Round trip of a vector through NED and back.
    v = np.array([1.0, -2.0, 3.0])
    back = ned_vector_to_ecef(ecef_vector_to_ned(v, 0.3, -1.2), 0.3, -1.2)
    np.testing.assert_allclose(back, v, atol=1e-15)


@pytest.mark.construct
@pytest.mark.req("CONV-4.1-02")
@pytest.mark.parametrize(("lat_deg", "lon_deg"), [(0, 0), (-30, 140), (60, -75), (89.5, 10)])
def test_point_directly_above(lat_deg: float, lon_deg: float) -> None:
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    lower = geodetic_to_ecef(lat, lon, 200.0)
    upper = geodetic_to_ecef(lat, lon, 1200.0)
    rng, _, el = range_azimuth_elevation(lower, upper)
    # Both points lie on the same ellipsoid normal, 1000 m apart.
    # Range: two ECEF vectors of ~6.4e6 m each carry ~1e-9 m of rounding.
    assert rng == pytest.approx(1000.0, abs=1e-8)
    # The horizontal residual is ~1e-9 m over 1000 m: about 1e-12 rad.
    assert el == pytest.approx(math.pi / 2, abs=1e-9)
    # Looking straight down from the upper point.
    _, _, el_down = range_azimuth_elevation(upper, lower)
    assert el_down == pytest.approx(-math.pi / 2, abs=1e-9)


@pytest.mark.construct
@pytest.mark.req("CONV-4.1-02")
@pytest.mark.parametrize("separation_deg", [0.01, 1.0, 10.0])
def test_due_north_on_a_sphere(separation_deg: float) -> None:
    # On a sphere of radius R, two points at height h on one meridian, central
    # angle d apart: the chord makes the angle d/2 with each local horizontal,
    # so the elevation is -d/2, and the range is 2 (R + h) sin(d/2).
    h, d = 500.0, math.radians(separation_deg)
    lat1 = math.radians(-30.0)
    p1 = geodetic_to_ecef(lat1, 0.7, h, SPHERE)
    p2 = geodetic_to_ecef(lat1 + d, 0.7, h, SPHERE)
    rng, az, el = range_azimuth_elevation(p1, p2, SPHERE)
    assert rng == pytest.approx(2 * (SPHERE.a_m + h) * math.sin(d / 2), abs=1e-8)
    assert _angle_error(az, 0.0) <= 1e-12
    # Angles come from components of ~1e-9 m rounding over >= 1.1 km: < 1e-12 rad.
    assert el == pytest.approx(-d / 2, abs=1e-12)
    # A flipped sign (looking up), or a full-angle drop, fails.
    assert el < 0


@pytest.mark.construct
@pytest.mark.req("CONV-4.1-02")
@pytest.mark.parametrize("separation_deg", [0.01, 1.0, 10.0])
def test_due_east_along_the_equator(separation_deg: float) -> None:
    # The equator of any ellipsoid of revolution is a circle of radius a, and
    # its normals point to the centre, so the sphere result holds exactly.
    h, d = 3000.0, math.radians(separation_deg)
    p1 = geodetic_to_ecef(0.0, 1.0, h)
    p2 = geodetic_to_ecef(0.0, 1.0 + d, h)
    rng, az, el = range_azimuth_elevation(p1, p2)
    assert rng == pytest.approx(2 * (WGS84.a_m + h) * math.sin(d / 2), abs=1e-8)
    assert az == pytest.approx(math.pi / 2, abs=1e-12)
    assert el == pytest.approx(-d / 2, abs=1e-12)


@pytest.mark.construct
@pytest.mark.req("CONV-4.1-02")
@pytest.mark.parametrize(("lat_deg", "separation_deg"), [(-30.0, 0.5), (45.0, 2.0), (70.0, 5.0)])
def test_due_north_on_wgs84(lat_deg: float, separation_deg: float) -> None:
    # Both points and both normals lie in one meridian plane. The chord turns
    # through the angle between the two normals, which is exactly the change in
    # geodetic latitude, so el(1->2) + el(2->1) = -(lat2 - lat1) on any
    # ellipsoid. Each end sees the other below its horizon (negative elevation),
    # and the azimuths are exactly north and south.
    lat1 = math.radians(lat_deg)
    lat2 = lat1 + math.radians(separation_deg)
    p1 = geodetic_to_ecef(lat1, -1.1, 800.0)
    p2 = geodetic_to_ecef(lat2, -1.1, 800.0)
    _, az12, el12 = range_azimuth_elevation(p1, p2)
    _, az21, el21 = range_azimuth_elevation(p2, p1)
    assert _angle_error(az12, 0.0) <= 1e-12
    assert _angle_error(az21, math.pi) <= 1e-12
    assert el12 < 0 and el21 < 0
    assert el12 + el21 == pytest.approx(-(lat2 - lat1), abs=1e-12)
    # The latitude-dependent curvature makes the two drops differ slightly,
    # by much less than either.
    assert abs(el12 - el21) < 0.01 * abs(el12)


@pytest.mark.unit
def test_azimuth_quadrants_and_wrap() -> None:
    # From (0, 0), a point 1e-4 rad north and 1e-4 rad west. At the equator a
    # step in latitude covers M = a (1 - e^2) per radian and a step in
    # longitude N = a, so the direction is atan2(-N, M) = 360 - atan(1/(1 - e^2))
    # = 314.807 degrees, not 315. Second-order terms are ~1e-4 relative, so
    # 0.01 degree. A swapped north/east would give 45.19 degrees.
    origin = geodetic_to_ecef(0.0, 0.0, 0.0)
    north_west = geodetic_to_ecef(1e-4, -1e-4, 0.0)
    _, az, _ = range_azimuth_elevation(origin, north_west)
    expected = 360.0 - math.degrees(math.atan(1.0 / (1.0 - WGS84.e2)))
    assert math.degrees(float(az)) == pytest.approx(expected, abs=0.01)
    assert wrap_two_pi(-1e-300) == 0.0
    assert wrap_two_pi(-math.pi / 2) == pytest.approx(3 * math.pi / 2)
    assert wrap_two_pi(2 * math.pi) == 0.0


@pytest.mark.unit
def test_coincident_points_have_no_direction() -> None:
    p = geodetic_to_ecef(0.1, 0.2, 10.0)
    rng, az, el = range_azimuth_elevation(p, p)
    assert rng == 0.0
    assert math.isnan(az) and math.isnan(el)


@pytest.mark.unit
def test_radii_of_curvature() -> None:
    # Closed forms: at the equator N = a and M = a (1 - e^2); at the poles
    # N = M = a / sqrt(1 - e^2).
    a, e2 = WGS84.a_m, WGS84.e2
    assert WGS84.prime_vertical_radius_m(0.0) == a
    assert WGS84.meridian_radius_m(0.0) == pytest.approx(a * (1 - e2), rel=1e-15)
    polar = a / math.sqrt(1 - e2)
    assert WGS84.prime_vertical_radius_m(math.pi / 2) == pytest.approx(polar, rel=1e-15)
    assert WGS84.meridian_radius_m(math.pi / 2) == pytest.approx(polar, rel=1e-15)


@pytest.mark.reference
def test_wgs84_parameters_match_proj() -> None:
    # Source: PROJ's built-in ellipsoid list (pyproj.Geod(ellps="WGS84")),
    # independent of the constants written in link_lyrebird.geometry.ellipsoid.
    proj = Geod(ellps="WGS84")
    assert proj.a == WGS84.a_m
    assert proj.f == pytest.approx(WGS84.f, rel=1e-15)
    assert proj.b == pytest.approx(WGS84.b_m, rel=1e-15)


@pytest.mark.unit
def test_ellipsoid_rejects_bad_parameters() -> None:
    with pytest.raises(ValueError, match="semi-major"):
        Ellipsoid("bad", 0.0, 0.0)
    with pytest.raises(ValueError, match="flattening"):
        Ellipsoid("bad", 1.0, 1.0)
