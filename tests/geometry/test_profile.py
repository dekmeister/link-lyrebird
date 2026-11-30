"""Path profiles from a DEM (design doc 7.1 and 7.2; PLAN.md Stage 8).

Expected heights come from the synthetic terrain definitions in
tests/synthetic/terrain.py (known by construction) and, for orthometric
DEMs, from the linear synthetic geoid N = lat/4 - lon/8 + 3 m of
tests/synthetic/geoid.py, which PROJ's bilinear interpolation reproduces
exactly. Nothing here is derived from the code under test.
"""

import math
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import australia_linear_grid, linear_undulation
from synthetic.terrain import Box, flat, ridge, write_geographic_dem, write_projected_dem

from link_lyrebird.geometry.datum import GeoidGrid
from link_lyrebird.geometry.geodesic import geodesic_inverse
from link_lyrebird.geometry.profile import Profile, extract_profile, point_count
from link_lyrebird.ingest.dem import DemReader, TerrainError, open_dem

# float32 storage (below 1e-4 m under 1 000 m) plus double-precision arithmetic.
STORED_TOLERANCE_M = 1e-3

LAT0 = math.radians(-30.0)
WEST, NORTH = 139.98, -29.98
STEP_DEG = 0.0005


def _flat_dem(tmp_path: Path, height_m: float, holes: tuple[Box, ...] = ()) -> Path:
    return write_geographic_dem(
        tmp_path / "flat dem ü.tif",
        flat(height_m),
        west_deg=WEST,
        north_deg=NORTH,
        step_deg=STEP_DEG,
        columns=80,
        rows=80,
        holes=holes,
    )


def _profile(dem: DemReader, lon1: float, lon2: float, lat: float = -30.0) -> Profile:
    lat_r = math.radians(lat)
    return extract_profile(
        lat_r,
        math.radians(lon1),
        lat_r,
        math.radians(lon2),
        dem.ellipsoidal_height_m,
        dem.spacing_m(lat_r),
    )


@pytest.mark.construct
@pytest.mark.req("CONV-7.2-02")
@pytest.mark.req("CONV-7.1-02")
def test_flat_dem_gives_constant_profile_in_both_height_references(tmp_path: Path) -> None:
    # PLAN.md Stage 8: "on a flat synthetic DEM, profile heights equal the constant height at
    # every sample, in both height references".
    # Orthometric DEM (H = 215 m in datum "AHD"), synthetic geoid N = lat/4 - lon/8 + 3:
    #   ellipsoidal h = 215 + N(lat, lon); recovered H = h - N = 215 at every sample.
    grid_path = australia_linear_grid(tmp_path / "geoid.gtx")
    dem = open_dem(_flat_dem(tmp_path, 215.0), "AHD", "DTM", {"AHD": grid_path})
    profile = _profile(dem, 139.99, 140.01)
    lat_deg, lon_deg = np.degrees(profile.lat_rad), np.degrees(profile.lon_rad)
    expected_h = 215.0 + linear_undulation(lat_deg, lon_deg)
    assert profile.complete
    assert np.max(np.abs(profile.height_m - expected_h)) < STORED_TOLERANCE_M
    with_n = profile.with_geoid(GeoidGrid(grid_path, "AHD"))
    assert np.max(np.abs(with_n.msl_m - 215.0)) < STORED_TOLERANCE_M
    # Ellipsoidal DEM: the stored value is already h.
    ellipsoidal = open_dem(_flat_dem(tmp_path, 215.0), "WGS84_ellipsoid", "DTM", {})
    p2 = _profile(ellipsoidal, 139.99, 140.01)
    assert np.max(np.abs(p2.height_m - 215.0)) < STORED_TOLERANCE_M


@pytest.mark.construct
@pytest.mark.req("CONV-7.2-01")
def test_profile_follows_the_geodesic_at_no_coarser_than_native_spacing(tmp_path: Path) -> None:
    dem = open_dem(_flat_dem(tmp_path, 10.0), "WGS84_ellipsoid", "DTM", {})
    lat1, lon1 = math.radians(-29.995), math.radians(139.99)
    lat2, lon2 = math.radians(-30.01), math.radians(140.015)
    spacing = dem.spacing_m(lat1)
    # Native spacing at 30 S for 0.0005 deg pixels (WGS 84 radii): east-west
    # N cos(lat) dlon = 6 383 588 m x 0.8660 x 8.727e-6 rad = 48.2 m; north-south
    # M dlat = 6 352 271 m x 8.727e-6 = 55.4 m; the smaller is used.
    assert spacing == pytest.approx(48.2, abs=0.1)
    profile = extract_profile(lat1, lon1, lat2, lon2, dem.ellipsoidal_height_m, spacing)
    total = float(geodesic_inverse(lat1, lon1, lat2, lon2).distance_m)
    assert profile.length_m == pytest.approx(total, rel=1e-12)
    assert np.max(np.diff(profile.distance_m)) <= spacing
    # Both ground points are the profile's ends, exactly.
    assert (profile.lat_rad[0], profile.lon_rad[0]) == (lat1, lon1)
    assert (profile.lat_rad[-1], profile.lon_rad[-1]) == (lat2, lon2)
    # Every point is on the geodesic: its distances to the two ends add up to the total.
    to_start = geodesic_inverse(lat1, lon1, profile.lat_rad, profile.lon_rad).distance_m
    to_end = geodesic_inverse(profile.lat_rad, profile.lon_rad, lat2, lon2).distance_m
    assert np.max(np.abs(to_start + to_end - total)) < 1e-6  # 1 um: Karney is ~15 nm accurate
    assert np.allclose(to_start, profile.distance_m, atol=1e-6)


@pytest.mark.unit
def test_point_count_keeps_every_gap_within_the_spacing() -> None:
    # 1 000 m at 30 m: ceil(33.33) = 34 gaps, 35 points; 29.4 m gaps.
    assert point_count(1000.0, 30.0) == 35
    assert point_count(900.0, 30.0) == 31  # exactly 30 gaps
    assert point_count(0.0, 30.0) == 2
    with pytest.raises(ValueError):
        point_count(100.0, 0.0)


@pytest.mark.construct
@pytest.mark.req("CONV-7.1-03")
def test_heights_are_bilinear_between_pixel_centres(tmp_path: Path) -> None:
    # Ridge crest on lon 140.0 (a pixel boundary: 139.98 + 40 x 0.0005), peak 100 m, half
    # width 0.01 deg. Pixel centres either side are at 139.99975 and 140.00025, each
    # 0.00025 deg from the crest, holding 100 x (1 - 0.025) = 97.5 m. Bilinear between them
    # gives 97.5 m at the crest, not 100 m (nearest neighbour would also give 97.5 m, so
    # check a quarter-pixel point too): at 140.0 + 0.000125 the two centres either side
    # are 140.00025 (97.5 m, weight 0.75) and 139.99975 (97.5 m, weight 0.25) -> 97.5 m;
    # at 140.0 + 0.0005 (centres 140.00025 at 97.5 and 140.00075 at 92.5, halfway)
    # -> 95.0 m, which is also the true ridge height there (linear flank).
    path = write_geographic_dem(
        tmp_path / "ridge.tif",
        ridge(140.0, 0.01, 100.0),
        west_deg=WEST,
        north_deg=NORTH,
        step_deg=STEP_DEG,
        columns=80,
        rows=80,
    )
    dem = open_dem(path, "WGS84_ellipsoid", "DTM", {})
    lat = np.radians(np.full(4, -30.0))
    lon = np.radians([140.0, 140.000125, 140.0005, 140.000375])
    # 140.000375 lies 1/4 of the way from 140.00025 (97.5) to 140.00075 (92.5):
    # 0.75 x 97.5 + 0.25 x 92.5 = 96.25 m.
    expected = [97.5, 97.5, 95.0, 96.25]
    assert np.allclose(dem.native_height_m(lat, lon), expected, atol=STORED_TOLERANCE_M)


@pytest.mark.unit
@pytest.mark.req("CONV-7.1-04")
def test_nodata_and_outside_coverage_give_no_height_not_zero(tmp_path: Path) -> None:
    hole = Box(139.999, 140.001, -30.01, -29.99)
    dem = open_dem(_flat_dem(tmp_path, 50.0, (hole,)), "WGS84_ellipsoid", "DTM", {})
    crossing = _profile(dem, 139.99, 140.01)
    assert not crossing.complete
    missing = np.isnan(crossing.height_m)
    lon_deg = np.degrees(crossing.lon_rad)
    # Every point whose bilinear cell touches the hole is missing; none is 0 m.
    assert np.all(missing[np.abs(lon_deg - 140.0) < 0.001])
    assert not np.any(crossing.height_m[~missing] == 0.0)
    assert np.all(np.abs(crossing.height_m[~missing] - 50.0) < STORED_TOLERANCE_M)
    # Leaving coverage: the DEM ends at 139.98 + 80 x 0.0005 = 140.02 deg.
    leaving = _profile(dem, 140.005, 140.03)
    assert not leaving.complete
    assert np.all(np.isnan(leaving.height_m[np.degrees(leaving.lon_rad) > 140.02]))


@pytest.mark.reference
@pytest.mark.req("CONV-7.1-02")
def test_same_terrain_in_two_crss_gives_agreeing_profiles(tmp_path: Path) -> None:
    # The same ridge (crest 140.0 E, peak 120 m, base 20 m, half width 0.01 deg) written on an
    # EPSG:4326 grid (0.0003 deg) and an EPSG:7854 grid (GDA2020 / MGA zone 54, 30 m).
    # Resampling tolerance: both grids reproduce a linear flank exactly (up to the slight
    # curvature of lon against easting), and at the crest bilinear interpolation cuts the
    # peak by at most g s / 2 for slope g and pixel side s across the ridge:
    #   g = 100 m / (0.01 deg x 96 486 m/deg at 30 S) = 0.1036; s = 28.9 m and 30 m;
    #   bound = 0.1036 x (28.9 + 30) / 2 = 3.05 m. The same bound holds at the ridge's feet
    #   (139.99 and 140.01), the other two kinks. Away from all three kinks (> 2 pixels of
    #   either grid) both grids are exact on the linear pieces, so they agree to 0.05 m.
    fn = ridge(140.0, 0.01, 120.0, 20.0)
    geo = write_geographic_dem(
        tmp_path / "geo.tif",
        fn,
        west_deg=139.97,
        north_deg=-29.97,
        step_deg=0.0003,
        columns=200,
        rows=200,
    )
    # Projected grid around (403 550 E, 6 680 794 N), the MGA 54 position of 140 E, 30 S.
    proj = write_projected_dem(
        tmp_path / "proj.tif",
        fn,
        epsg=7854,
        west_m=400_600.0,
        north_m=6_683_800.0,
        step_m=30.0,
        columns=200,
        rows=200,
    )
    a = open_dem(geo, "WGS84_ellipsoid", "DTM", {})
    b = open_dem(proj, "ellipsoidal", "DTM", {})
    lat = math.radians(-30.0)
    spacing = min(a.spacing_m(lat), b.spacing_m(lat))
    pa = extract_profile(
        lat, math.radians(139.985), lat, math.radians(140.015), a.ellipsoidal_height_m, spacing
    )
    hb = b.ellipsoidal_height_m(pa.lat_rad, pa.lon_rad)
    assert pa.complete and not np.any(np.isnan(hb))
    diff = np.abs(pa.height_m - hb)
    assert np.max(diff) <= 3.05
    lon_deg = np.degrees(pa.lon_rad)
    kinks = np.array([139.99, 140.0, 140.01])
    far = np.min(np.abs(lon_deg[:, None] - kinks[None, :]), axis=1) > 0.0007  # > 2 pixels
    assert np.max(diff[far]) < 0.05


@pytest.mark.unit
def test_dem_without_geoid_grid_for_an_orthometric_datum_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TerrainError, match="needs a geoid grid"):
        open_dem(_flat_dem(tmp_path, 1.0), "EGM2008", "DSM", {})


@pytest.mark.unit
def test_curved_heights_add_the_bulge_and_raw_heights_do_not(tmp_path: Path) -> None:
    # Bulge at mid-path of a 20 km path with a_e = 8 500 km: d1 d2 / (2 a_e)
    # = 10 000 x 10 000 / 17 000 000 = 5.882 m; zero at both ends.
    d = np.linspace(0.0, 20_000.0, 5)
    zero = np.zeros(5)
    p = Profile(d, zero, zero, zero, zero, np.zeros(5, dtype=bool))
    curved = p.curved(8_500_000.0)
    assert curved[0] == 0.0 and curved[-1] == 0.0
    assert curved[2] == pytest.approx(100e6 / 17e6, rel=1e-12)
    assert np.all(p.height_m == 0.0)  # the raw profile is unchanged
