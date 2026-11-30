"""The Stage 8 synthetic DEM and building fixtures are what they claim to be.

These tests read the written files back through rasterio and pyogrio (GDAL, the
reference reader of design doc 7.1) and compare with values worked out by hand
from the terrain definitions in tests/synthetic/terrain.py. They are the oracle
for the Stage 8 terrain tests, so they must be right before those tests rely on
them.
"""

import struct
from pathlib import Path

import numpy as np
import pytest
from synthetic.terrain import (
    NODATA,
    Box,
    Building,
    flat,
    plateau,
    polygon_wkb,
    ridge,
    write_buildings_gpkg,
    write_geographic_dem,
    write_projected_dem,
)

from link_lyrebird.ingest.gis import offline_env

# float32 storage: half a unit in the last place is below 1e-4 m for heights under 1 000 m;
# 1e-3 m leaves room for the double-precision pixel-centre arithmetic as well.
STORED_TOLERANCE_M = 1e-3

pytestmark = pytest.mark.req("CONV-7.1-01")


@pytest.mark.construct
def test_flat_dem_is_constant_with_the_declared_crs(tmp_path: Path) -> None:
    import rasterio

    path = write_geographic_dem(
        tmp_path / "flat.tif",
        flat(215.0),
        west_deg=140.0,
        north_deg=-30.0,
        step_deg=0.001,
        columns=7,
        rows=5,
    )
    with offline_env(), rasterio.open(path) as dem:
        values = dem.read(1)
        assert dem.crs.to_epsg() == 4326
        assert dem.nodata == NODATA
        assert values.shape == (5, 7)
        assert dem.bounds.left == pytest.approx(140.0, abs=1e-12)
        assert dem.bounds.top == pytest.approx(-30.0, abs=1e-12)
    assert np.all(np.abs(values - 215.0) < STORED_TOLERANCE_M)


@pytest.mark.construct
def test_ridge_crest_and_flanks_follow_the_triangle(tmp_path: Path) -> None:
    import rasterio

    # Grid: west 140.000, step 0.001 deg, so column c has its centre at 140.000 + (c + 0.5) * 0.001.
    # Column 10 is centred on 140.0105, the crest meridian lon0.
    # Ridge: base 100 m, peak 300 m, half width 0.005 deg. At k columns from the crest
    # the fraction is 1 - k * 0.001 / 0.005 = 1 - 0.2 k, so height = 100 + 200 * (1 - 0.2 k):
    # k=0 -> 300, k=1 -> 260, k=2 -> 220, k=3 -> 180, k=4 -> 140, k>=5 -> 100.
    path = write_geographic_dem(
        tmp_path / "ridge.tif",
        ridge(140.0105, 0.005, 300.0, 100.0),
        west_deg=140.0,
        north_deg=-30.0,
        step_deg=0.001,
        columns=21,
        rows=3,
    )
    expected_by_k = {0: 300.0, 1: 260.0, 2: 220.0, 3: 180.0, 4: 140.0, 5: 100.0, 10: 100.0}
    with offline_env(), rasterio.open(path) as dem:
        values = dem.read(1)
    for k, expected in expected_by_k.items():
        for column in (10 - k, 10 + k):
            assert np.all(np.abs(values[:, column] - expected) < STORED_TOLERANCE_M), (k, column)
    # Constant along the ridge (north-south), so every row is the same.
    assert np.all(values == values[0])
    # The crest is the unique maximum, in the column on the crest meridian.
    assert int(np.argmax(values[0])) == 10
    assert np.count_nonzero(values[0] == values[0].max()) == 1


@pytest.mark.construct
def test_plateau_has_a_step_edge(tmp_path: Path) -> None:
    import rasterio

    # Box 140.0040 to 140.0070 deg holds the pixel centres of columns 4, 5 and 6
    # (140.0045, 140.0055, 140.0065) and excludes columns 3 and 7 (140.0035, 140.0075),
    # so no centre sits on a box edge.
    path = write_geographic_dem(
        tmp_path / "plateau.tif",
        plateau(140.0040, 140.0070, -30.0, -29.9, 80.0, 10.0),
        west_deg=140.0,
        north_deg=-29.99,
        step_deg=0.001,
        columns=10,
        rows=2,
    )
    with offline_env(), rasterio.open(path) as dem:
        values = dem.read(1)
    inside = np.zeros(10, dtype=bool)
    inside[[4, 5, 6]] = True
    assert np.all(np.abs(values[0, inside] - 80.0) < STORED_TOLERANCE_M)
    assert np.all(np.abs(values[0, ~inside] - 10.0) < STORED_TOLERANCE_M)


@pytest.mark.construct
def test_nodata_hole_is_marked_and_nothing_else(tmp_path: Path) -> None:
    import rasterio

    # Hole box covers the centres of columns 3 and 4 in rows 1 and 2 only:
    # lon 140.0035 to 140.0045 (centres 140.0035 and 140.0045), lat -30.0035 to -30.0015
    # (row r centre = -30 + ... north - (r + 0.5) * step = -30.0005, -30.0015, -30.0025, ...).
    hole = Box(140.0034, 140.0046, -30.0026, -30.0014)
    path = write_geographic_dem(
        tmp_path / "hole.tif",
        flat(50.0),
        west_deg=140.0,
        north_deg=-30.0,
        step_deg=0.001,
        columns=8,
        rows=5,
        holes=[hole],
    )
    expected = np.zeros((5, 8), dtype=bool)
    expected[1:3, 3:5] = True  # rows 1 and 2 (centres -30.0015, -30.0025), columns 3 and 4
    with offline_env(), rasterio.open(path) as dem:
        values = dem.read(1)
        masked = dem.read(1, masked=True)
    assert np.array_equal(values == NODATA, expected)
    assert np.array_equal(np.ma.getmaskarray(masked), expected)
    assert np.all(np.abs(values[~expected] - 50.0) < STORED_TOLERANCE_M)


@pytest.mark.construct
def test_projected_dem_holds_the_same_terrain_at_its_pixel_centres(tmp_path: Path) -> None:
    import pyproj
    import rasterio

    # The ridge is defined by longitude, so its height at any place is known without the
    # fixture: take each stored pixel's centre from the *reader's* transform, convert to
    # longitude and latitude with PROJ (EPSG:28353, GDA94 / MGA zone 53), and the stored value
    # must equal the ridge formula there. A transposed, flipped or mis-origined grid fails.
    crest_lon, half_width, peak, base = 135.2, 0.01, 500.0, 100.0
    to_projected = pyproj.Transformer.from_crs(4326, 28353, always_xy=True)
    west, north = to_projected.transform(135.18, -30.0)
    path = write_projected_dem(
        tmp_path / "mga.tif",
        ridge(crest_lon, half_width, peak, base),
        epsg=28353,
        west_m=round(west),
        north_m=round(north),
        step_m=30.0,
        columns=120,
        rows=12,
    )
    to_geodetic = pyproj.Transformer.from_crs(28353, 4326, always_xy=True)
    with offline_env(), rasterio.open(path) as dem:
        assert dem.crs.to_epsg() == 28353
        values = dem.read(1)
        seen_flank = False
        for row, column in [(0, 0), (3, 30), (6, 60), (11, 119), (5, 66), (2, 75), (9, 90)]:
            easting, northing = dem.xy(row, column)
            lon, _lat = to_geodetic.transform(easting, northing)
            fraction = max(0.0, 1.0 - abs(lon - crest_lon) / half_width)
            expected = base + (peak - base) * fraction
            assert abs(values[row, column] - expected) < STORED_TOLERANCE_M, (row, column)
            seen_flank |= base < expected < peak
    assert seen_flank  # at least one sampled pixel is on a slope, not just on the base or crest
    assert values.max() > base + 0.5 * (peak - base)  # the ridge is really in the grid


def _read_polygon(wkb: bytes) -> list[tuple[float, float]]:
    """Exterior ring of a one-ring 2D polygon in little-endian WKB (OGC 06-103r4, 8.2.6)."""
    order, kind, rings = struct.unpack_from("<BII", wkb, 0)
    assert (order, kind, rings) == (1, 3, 1)
    (count,) = struct.unpack_from("<I", wkb, 9)
    return [struct.unpack_from("<dd", wkb, 13 + 16 * i) for i in range(count)]


@pytest.mark.construct
def test_buildings_geopackage_round_trips(tmp_path: Path) -> None:
    from pyogrio.raw import read

    buildings = [
        Building(140.001, 140.002, -30.002, -30.001, 12.5),
        Building(140.004, 140.0045, -30.0035, -30.003, 40.0),
    ]
    path = write_buildings_gpkg(tmp_path / "buildings ünï.gpkg", buildings)
    meta, _, geometry, fields = read(str(path))
    assert meta["crs"] == "EPSG:4326"
    assert list(meta["fields"]) == ["height_m"]
    assert list(fields[0]) == [12.5, 40.0]
    assert len(geometry) == 2
    for building, wkb in zip(buildings, geometry, strict=True):
        ring = _read_polygon(bytes(wkb))
        assert ring[0] == ring[-1]
        assert set(ring) == set(building.ring())  # same four corners, whatever the start corner


@pytest.mark.unit
def test_polygon_wkb_layout() -> None:
    # 1 byte order + 3 uint32 (type, rings, points) + 4 doubles of 2 coordinates = 13 + 16 * 4.
    ring = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0)]
    wkb = polygon_wkb(ring)
    assert len(wkb) == 13 + 16 * 4
    assert _read_polygon(wkb) == ring
