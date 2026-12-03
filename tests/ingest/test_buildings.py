"""Building footprints merged into profiles (design doc 7.4; decision 0019).

Expected heights are worked out from the footprints and terrain written by
the test (known by construction). The merge rules are the owner's choice in
decision 0019: ``add`` puts the building on the DEM; ``replace`` with heights
above ground takes the ground from the profile points just outside the
footprint; absolute tops replace the DEM; the end points are never raised.
"""

import math
import struct
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import write_gtx
from synthetic.terrain import Building, polygon_wkb, write_buildings_gpkg

from link_lyrebird.ingest.buildings import open_buildings, parse_polygons, points_in_rings
from link_lyrebird.ingest.dem import TerrainError
from link_lyrebird.ingest.source_crs import source_crs, to_internal

# A footprint 0.001 deg wide (east-west) across the line lat = -30.
FOOT = Building(140.0045, 140.0055, -30.01, -29.99, 20.0)
LAT = np.radians(np.full(11, -30.0))
LON = np.radians(np.linspace(140.0, 140.01, 11))  # 0.001 deg apart: index 5 is inside


def _gpkg(tmp_path: Path, buildings: list[Building], name: str = "b ü.gpkg") -> Path:
    return write_buildings_gpkg(tmp_path / name, buildings)


@pytest.mark.unit
def test_wkb_polygon_with_hole_and_multipolygon_parse() -> None:
    outer = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
    hole = [(4.0, 4.0), (6.0, 4.0), (6.0, 6.0), (4.0, 6.0), (4.0, 4.0)]
    # OGC WKB polygon with two rings, built by hand (little-endian, type 3).
    wkb = struct.pack("<BII", 1, 3, 2)
    for ring in (outer, hole):
        wkb += struct.pack("<I", len(ring)) + b"".join(struct.pack("<dd", *p) for p in ring)
    polygons = parse_polygons(wkb)
    assert len(polygons) == 1 and len(polygons[0]) == 2
    x = np.array([1.0, 5.0, 11.0, 9.9])
    y = np.array([1.0, 5.0, 5.0, 9.9])
    # Inside the outer ring, inside the hole (so outside), outside, inside near a corner.
    assert points_in_rings(x, y, polygons[0]).tolist() == [True, False, False, True]
    # MultiPolygon (type 6) of two single-ring polygons; a big-endian member is accepted.
    a = polygon_wkb([(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)])
    b_ring = [(5.0, 5.0), (6.0, 5.0), (6.0, 6.0), (5.0, 6.0), (5.0, 5.0)]
    b = struct.pack(">BII", 0, 3, 1) + struct.pack(">I", 5)
    b += b"".join(struct.pack(">dd", *p) for p in b_ring)
    multi = struct.pack("<BII", 1, 6, 2) + a + b
    assert len(parse_polygons(multi)) == 2
    # A 3D polygon (ISO type 1003) keeps x, y and drops z.
    z_ring = [(0.0, 0.0, 9.0), (1.0, 0.0, 9.0), (1.0, 1.0, 9.0), (0.0, 0.0, 9.0)]
    wkb_z = struct.pack("<BII", 1, 1003, 1) + struct.pack("<I", 4)
    wkb_z += b"".join(struct.pack("<ddd", *p) for p in z_ring)
    assert parse_polygons(wkb_z)[0][0].shape == (4, 2)
    with pytest.raises(ValueError, match="not a Polygon"):
        parse_polygons(struct.pack("<BIdd", 1, 1, 0.0, 0.0))  # a point


@pytest.mark.unit
@pytest.mark.req("CONV-7.4-01")
def test_add_puts_the_building_on_the_dem(tmp_path: Path) -> None:
    b = open_buildings(_gpkg(tmp_path, [FOOT]), "height_m", "above_ground", None, "add", {})
    terrain = np.full(11, 50.0)
    height, mask = b.merge(LAT, LON, terrain)
    # Only index 5 (140.005) is inside the footprint: 50 + 20 = 70 m there.
    assert mask.tolist() == [i == 5 for i in range(11)]
    assert height[5] == 70.0
    assert np.all(height[~mask] == 50.0)


@pytest.mark.unit
@pytest.mark.req("CONV-7.4-02")
def test_dsm_with_replace_does_not_count_the_building_twice(tmp_path: Path) -> None:
    # PLAN.md Stage 8. A DSM already holds the 20 m building on 50 m ground: 70 m inside
    # the footprint, 50 m outside. Replace with heights above ground takes the ground from
    # the points just outside the footprint (50 m) and adds 20 m: 70 m, not 90 m.
    b = open_buildings(_gpkg(tmp_path, [FOOT]), "height_m", "above_ground", None, "replace", {})
    dsm = np.full(11, 50.0)
    dsm[5] = 70.0
    height, mask = b.merge(LAT, LON, dsm)
    assert mask[5]
    assert height[5] == 70.0
    # The same building with add on that DSM would give 90 m: the rule matters.
    added = open_buildings(_gpkg(tmp_path, [FOOT], "a.gpkg"), "height_m", "above_ground", None,
                           "add", {})  # fmt: skip
    assert added.merge(LAT, LON, dsm)[0][5] == 90.0


@pytest.mark.unit
def test_replace_ground_is_the_lower_side_and_missing_stays_missing(tmp_path: Path) -> None:
    # A wider footprint covering indices 4 to 6 (140.004 to 140.006) on sloping ground.
    wide = Building(140.0035, 140.0065, -30.01, -29.99, 10.0)
    b = open_buildings(_gpkg(tmp_path, [wide]), "height_m", "above_ground", None, "replace", {})
    terrain = np.arange(11, dtype=float) * 2.0  # 0, 2, ..., 20 m
    height, mask = b.merge(LAT, LON, terrain)
    # Sides: index 3 (6 m) and index 7 (14 m); ground = 6 m; height = 16 m at 4, 5, 6.
    assert mask[4:7].all() and height[4:7].tolist() == [16.0, 16.0, 16.0]
    terrain[7] = math.nan
    height, _ = b.merge(LAT, LON, terrain)
    assert np.all(np.isnan(height[4:7]))  # a missing side gives no ground, not zero


@pytest.mark.unit
def test_absolute_tops_replace_with_datum_conversion(tmp_path: Path) -> None:
    # Top 80 m in datum "AHD" with a constant geoid N = 12 m: ellipsoidal 92 m.
    grid = write_gtx(tmp_path / "n.gtx", -31.0, 139.0, 0.5, 5, 5, lambda la, lo: la * 0 + 12.0)
    top = Building(140.0045, 140.0055, -30.01, -29.99, 80.0)
    b = open_buildings(_gpkg(tmp_path, [top]), "height_m", "absolute", "AHD", "replace",
                       {"AHD": grid})  # fmt: skip
    height, _ = b.merge(LAT, LON, np.full(11, 50.0))
    assert height[5] == pytest.approx(92.0, abs=1e-9)


@pytest.mark.unit
def test_end_points_are_never_raised(tmp_path: Path) -> None:
    # A footprint over the first point (140.0): P.526-16 section 4.5 wants the terrain under
    # the antenna there.
    over_start = Building(139.9995, 140.0015, -30.01, -29.99, 30.0)
    b = open_buildings(_gpkg(tmp_path, [over_start]), "height_m", "above_ground", None, "add", {})
    height, mask = b.merge(LAT, LON, np.zeros(11))
    assert not mask[0] and height[0] == 0.0
    assert mask[1] and height[1] == 30.0


@pytest.mark.unit
def test_overlapping_footprints_use_the_highest(tmp_path: Path) -> None:
    low = Building(140.0045, 140.0055, -30.01, -29.99, 10.0)
    b = open_buildings(_gpkg(tmp_path, [low, FOOT]), "height_m", "above_ground", None, "add", {})
    assert b.merge(LAT, LON, np.zeros(11))[0][5] == 20.0


@pytest.mark.unit
def test_bad_building_files_are_refused(tmp_path: Path) -> None:
    path = _gpkg(tmp_path, [FOOT])
    with pytest.raises(TerrainError, match="no attribute 'height'"):
        open_buildings(path, "height", "above_ground", None, "add", {})
    negative = _gpkg(tmp_path, [Building(140.0, 140.001, -30.0, -29.99, -5.0)], "n.gpkg")
    with pytest.raises(TerrainError, match="negative height"):
        open_buildings(negative, "height_m", "above_ground", None, "add", {})
    nan_height = _gpkg(tmp_path, [Building(140.0, 140.001, -30.0, -29.99, math.nan)], "x.gpkg")
    with pytest.raises(TerrainError, match="no usable"):
        open_buildings(nan_height, "height_m", "above_ground", None, "add", {})
    with pytest.raises(TerrainError, match="needs a geoid grid"):
        open_buildings(path, "height_m", "absolute", "AHD", "replace", {})


@pytest.mark.unit
@pytest.mark.req("CONV-7.4-01")
def test_geojson_footprints_read_the_same_as_geopackage(tmp_path: Path) -> None:
    # GeoJSON (RFC 7946: WGS 84 longitude, latitude) written by hand for FOOT.
    ring = [[140.0045, -30.01], [140.0055, -30.01], [140.0055, -29.99], [140.0045, -29.99],
            [140.0045, -30.01]]  # fmt: skip
    text = (
        '{"type": "FeatureCollection", "features": [{"type": "Feature", '
        '"properties": {"height_m": 20.0}, '
        f'"geometry": {{"type": "Polygon", "coordinates": [{ring}]}}}}]}}'
    )
    path = tmp_path / "b.geojson"
    path.write_text(text, encoding="utf-8")
    b = open_buildings(path, "height_m", "above_ground", None, "add", {})
    height, mask = b.merge(LAT, LON, np.full(11, 50.0))
    assert mask.tolist() == [i == 5 for i in range(11)] and height[5] == 70.0


@pytest.mark.unit
def test_rings_for_display_come_back_to_wgs84(tmp_path: Path) -> None:
    """The file's own corners, through a projected CRS and back (decision 0025)."""
    path = _gpkg(tmp_path, [FOOT])
    (ring,) = open_buildings(path, "height_m", "above_ground", None, "add", {}).rings()
    assert (ring.building, ring.polygon, ring.ring, ring.above_ground_m) == (0, 0, 0, 20.0)
    assert np.isnan(ring.absolute_top_m)
    # EPSG:4326 is the internal frame, so only degree-radian rounding is left.
    assert np.degrees(ring.lon_rad) == pytest.approx([p[0] for p in FOOT.ring()], abs=1e-12)
    assert np.degrees(ring.lat_rad) == pytest.approx([p[1] for p in FOOT.ring()], abs=1e-12)
    mga = source_crs("EPSG:7854")
    x, y = mga.xy(ring.lat_rad, ring.lon_rad)
    lat, lon = to_internal(mga, x, y)
    # PROJ's transverse Mercator inverse is good to well under 1e-11 rad (0.06 mm).
    assert lat == pytest.approx(ring.lat_rad, abs=1e-11)
    assert lon == pytest.approx(ring.lon_rad, abs=1e-11)
    assert abs(float(x[0])) > 1000.0  # it was projected
    (absolute,) = open_buildings(
        path, "height_m", "absolute", "WGS84_ellipsoid", "replace", {}
    ).rings()
    assert absolute.absolute_top_m == 20.0 and np.isnan(absolute.above_ground_m)
