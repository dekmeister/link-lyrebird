"""The tile folder of a synthetic DEM and image (PLAN.md Stage 12; decision 0024)."""

import gzip
import json
import math
import warnings
from pathlib import Path

import numpy as np
import pytest
from synthetic.terrain import Box, write_geographic_dem, write_projected_dem
from tiles.mesh_decoder import Mesh, decode

from link_lyrebird.scenario import load_scenario
from link_lyrebird.tiles import TilesError, build_tiles

WEST, NORTH, STEP, COLUMNS, ROWS = 140.1, -30.1, 0.01, 60, 40
SOUTH, EAST = NORTH - ROWS * STEP, WEST + COLUMNS * STEP
HOLE = Box(140.35, 140.45, -30.35, -30.25)


def plane(lon_deg: np.ndarray, lat_deg: np.ndarray) -> np.ndarray:
    return 400.0 + 200.0 * (lat_deg + 30.3) - 90.0 * (lon_deg - 140.4)


def write_image(path: Path) -> Path:
    """Four differently coloured quadrants over the DEM's extent."""
    import rasterio
    from rasterio.transform import from_origin

    rgb = np.zeros((3, ROWS, COLUMNS), dtype=np.uint8)
    rgb[0, :20, :] = 200  # north: red
    rgb[2, 20:, :] = 150  # south: blue
    rgb[1, :, 30:] = 90  # east: plus green
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=ROWS,
        width=COLUMNS,
        count=3,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_origin(WEST, NORTH, STEP, STEP),
    ) as dataset:
        dataset.write(rgb)
    return path


def write_scenario(folder: Path, environment: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "scenario.yaml"
    antenna = (
        "lever_arm_body: [0 m, 0 m, 0 m], mounting_ypr: [0 deg, 0 deg, 0 deg], "
        "pattern: {parametric: isotropic}, polarisation: rhcp"
    )
    site = "attitude_ypr: [0 deg, 0 deg, 0 deg]"
    path.write_text(
        f"""schema_version: 1
scenario: {{name: tiles, epoch_utc: 2026-01-01T00:00:00Z, gap_limit: 1 s}}
environment:
{environment}
platforms:
  - id: a
    position: {{lat: -30.2 deg, lon: 140.2 deg, height: 500 m, height_datum: WGS84_ellipsoid}}
    {site}
    antennas:
      - {{id: x, {antenna}, radio: {{tx_power: 1 W, feeder_loss: 0 dB}}}}
  - id: b
    position: {{lat: -30.3 deg, lon: 140.3 deg, height: 500 m, height_datum: WGS84_ellipsoid}}
    {site}
    antennas:
      - {{id: y, {antenna}, radio: {{feeder_loss: 0 dB, sensitivity: -100 dBm}}}}
links:
  - {{id: ab, tx: a/x, rx: b/y, frequency: 1 GHz, propagation: {{primary: {{model: itu_p525}}}}}}
""",
        encoding="utf-8",
    )
    return path


def build_inputs(folder: Path) -> Path:
    """The synthetic DEM, image and scenario of these tests; returns the scenario."""
    folder.mkdir(parents=True, exist_ok=True)
    write_geographic_dem(
        folder / "dem.tif",
        plane,
        west_deg=WEST,
        north_deg=NORTH,
        step_deg=STEP,
        columns=COLUMNS,
        rows=ROWS,
        holes=[HOLE],
    )
    write_image(folder / "image.tif")
    return write_scenario(
        folder,
        "  dem: {path: dem.tif, vertical_datum: WGS84_ellipsoid, kind: DTM}\n"
        "  imagery: {path: image.tif}",
    )


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("tiles with spaces é")
    build_tiles(load_scenario(build_inputs(folder)), folder / "out")
    return folder


def read_png(path: Path) -> np.ndarray:
    import rasterio
    from rasterio.errors import NotGeoreferencedWarning

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.open(path) as dataset:
            return np.asarray(dataset.read())


def tile_at(z: int, lat_deg: float, lon_deg: float) -> tuple[int, int, float, float]:
    """Column, row from the south, and the point's fractions east and north in the tile."""
    side = 180.0 / 2**z
    x, y = (lon_deg + 180.0) / side, (lat_deg + 90.0) / side
    return math.floor(x), math.floor(y), x % 1, y % 1


def mesh(root: Path, z: int, x: int, y: int) -> Mesh:
    return decode(gzip.decompress((root / "terrain" / f"{z}/{x}/{y}.terrain").read_bytes()))


@pytest.mark.e2e
@pytest.mark.req("CONV-12.2-01")
@pytest.mark.req("CONV-12.2-04")
def test_pyramid_is_complete(built: Path) -> None:
    out = built / "out"
    layer = json.loads((out / "terrain" / "layer.json").read_text(encoding="utf-8"))
    assert layer["format"] == "quantized-mesh-1.0"
    # Tile side / 64 must reach the DEM's 0.01 deg: 180 / 2^9 / 64 = 0.0055 (2^8 gives 0.011).
    assert layer["maxzoom"] == 9
    assert len(layer["available"]) == 10
    for z, ranges in enumerate(layer["available"]):
        want = {
            f"{x}/{y}"
            for r in ranges
            for x in range(r["startX"], r["endX"] + 1)
            for y in range(r["startY"], r["endY"] + 1)
        }
        for kind in ("terrain", "coverage"):
            found = (out / kind / str(z)).glob("*/*")
            files = {f"{p.parent.name}/{p.stem}" for p in found if p.is_file()}
            assert files == want
        for lat, lon in ((NORTH, WEST), (SOUTH, EAST), (NORTH, EAST), (SOUTH, WEST)):
            x, y, _, _ = tile_at(z, lat, lon)
            assert f"{x}/{y}" in want
        if z:  # every tile's parent exists
            for name in want:
                x, y = (int(v) for v in name.split("/"))
                assert (out / "terrain" / str(z - 1) / str(x // 2) / f"{y // 2}.terrain").is_file()


@pytest.mark.e2e
def test_sampled_terrain_tile_holds_the_dem_height(built: Path) -> None:
    z = 9
    x, y, _, _ = tile_at(z, -30.2, 140.2)
    tile = mesh(built / "out", z, x, y)
    side = 180.0 / 2**z
    compared = 0
    for i in range(len(tile.u)):
        lon = -180.0 + (x + tile.u[i] / 32767) * side
        lat = -90.0 + (y + tile.v[i] / 32767) * side
        inside = WEST + STEP < lon < EAST - STEP and SOUTH + STEP < lat < NORTH - STEP
        near_hole = (
            HOLE.lon_min_deg - 2 * STEP < lon < HOLE.lon_max_deg + 2 * STEP
            and HOLE.lat_min_deg - 2 * STEP < lat < HOLE.lat_max_deg + 2 * STEP
        )
        if not inside or near_hole:
            continue
        compared += 1
        # Bilinear sampling of a plane is exact; what is left is half a storage step, the
        # DEM's float32 heights (under 1e-4 m, see synthetic.terrain) and float32 bounds.
        want = float(plane(np.float64(lon), np.float64(lat)))
        step = (tile.high_m - tile.low_m) / 32767
        assert tile.height_m(i) == pytest.approx(want, abs=0.5 * step + 3e-4)
    assert compared > 500


@pytest.mark.e2e
@pytest.mark.req("CONV-12.2-05")
def test_missing_terrain_is_drawn_on_the_ellipsoid_and_marked(built: Path) -> None:
    z = 9

    def alpha(lat: float, lon: float) -> int:
        x, y, east, north = tile_at(z, lat, lon)
        image = read_png(built / "out" / "coverage" / f"{z}/{x}/{y}.png")
        return int(image[3, int((1 - north) * 256), int(east * 256)])

    assert alpha(-30.30, 140.40) == 255  # inside the hole
    assert alpha(-30.20, 140.20) == 0  # covered
    assert alpha(-30.15, 140.60) == 0  # covered; a north-south flip would not be
    assert alpha(NORTH + 0.03, 140.20) == 255  # north of the DEM
    x, y, east, north = tile_at(z, -30.30, 140.40)
    tile = mesh(built / "out", z, x, y)
    nearest = min(
        range(len(tile.u)),
        key=lambda i: (tile.u[i] / 32767 - east) ** 2 + (tile.v[i] / 32767 - north) ** 2,
    )
    assert tile.height_m(nearest) == pytest.approx(0.0, abs=0.02)  # one storage step of ~450 m
    record = json.loads((built / "out" / "tiles.json").read_text(encoding="utf-8"))
    assert "must mark" in record["terrain"]["missing_terrain"]


@pytest.mark.e2e
@pytest.mark.req("CONV-12.2-01")
def test_sampled_image_tile_has_the_expected_colours(built: Path) -> None:
    layer = json.loads((built / "out" / "tiles.json").read_text(encoding="utf-8"))["imagery"]
    z = layer["max_zoom"]
    for lat, lon, want in (
        (-30.2, 140.2, (200, 0, 0, 255)),
        (-30.2, 140.6, (200, 90, 0, 255)),
        (-30.4, 140.2, (0, 0, 150, 255)),
        (-30.4, 140.6, (0, 90, 150, 255)),
        (-30.05, 140.2, (0, 0, 0, 0)),  # outside the image: transparent
    ):
        x, y, east, north = tile_at(z, lat, lon)
        path = built / "out" / "imagery" / f"{z}/{x}/{y}.png"
        if want[3] == 0 and not path.exists():
            continue
        pixel = read_png(path)[:, int((1 - north) * 256), int(east * 256)]
        assert tuple(int(v) for v in pixel) == want


@pytest.mark.e2e
def test_same_inputs_give_the_same_bytes(built: Path) -> None:
    again = built / "again"
    build_tiles(load_scenario(built / "scenario.yaml"), again)
    first = {p.relative_to(built / "out"): p.read_bytes() for p in (built / "out").rglob("*.*")}
    second = {p.relative_to(again): p.read_bytes() for p in again.rglob("*.*")}
    assert first == second


@pytest.mark.unit
def test_refusals(built: Path, tmp_path: Path) -> None:
    scenario = load_scenario(built / "scenario.yaml")
    with pytest.raises(TilesError, match="already exists"):
        build_tiles(scenario, built / "out")
    with pytest.raises(TilesError, match="max-zoom"):
        build_tiles(scenario, tmp_path / "x", max_zoom=99)
    empty = load_scenario(write_scenario(tmp_path / "none", "  k_factor: 1.3333"))
    with pytest.raises(TilesError, match="no environment"):
        build_tiles(empty, tmp_path / "y")


@pytest.mark.e2e
@pytest.mark.req("CONV-12.2-01")
@pytest.mark.req("CONV-12.2-05")
def test_projected_dem_and_image_give_tiles_at_every_level(tmp_path: Path) -> None:
    """Root tiles span the globe, where a projected CRS (here MGA 54) is not defined."""
    import rasterio
    from rasterio.transform import from_origin

    # 140 E, 30 S is (403 550 E, 6 680 794 N) in MGA 54 (tests/cli/test_cli_profile.py).
    west_m, north_m, step_m, size = 397_500.0, 6_686_800.0, 100.0, 120
    write_projected_dem(
        tmp_path / "dem.tif", lambda lon, lat: 300.0 + 500.0 * (lat + 30.0) + 900.0 * (lon - 140.0),
        epsg=7854, west_m=west_m, north_m=north_m, step_m=step_m, columns=size, rows=size,
    )  # fmt: skip
    with rasterio.open(
        tmp_path / "image.tif", "w", driver="GTiff", height=size, width=size, count=1,
        dtype="uint8", crs="EPSG:7854", transform=from_origin(west_m, north_m, step_m, step_m),
    ) as dataset:  # fmt: skip
        dataset.write(np.full((1, size, size), 77, dtype=np.uint8))
    scenario = write_scenario(
        tmp_path,
        "  dem: {path: dem.tif, vertical_datum: ellipsoidal, kind: DTM}\n"
        "  imagery: {path: image.tif}",
    )
    record = build_tiles(load_scenario(scenario), tmp_path / "out")
    out = tmp_path / "out"
    z = record["terrain"]["max_zoom"]
    x, y, _, _ = tile_at(z, -30.0, 140.0)
    tile = mesh(out, z, x, y)
    side = 180.0 / 2**z
    compared = 0
    for i in range(len(tile.u)):
        lon, lat = -180 + (x + tile.u[i] / 32767) * side, -90 + (y + tile.v[i] / 32767) * side
        if abs(lon - 140.0) > 0.04 or abs(lat + 30.0) > 0.04:
            continue
        compared += 1
        want = 300.0 + 500.0 * (lat + 30.0) + 900.0 * (lon - 140.0)
        # The plane in degrees is very nearly a plane on the 100 m grid: bilinear sampling
        # leaves under 1 mm, plus half a storage step and the DEM's float32.
        step = (tile.high_m - tile.low_m) / 32767
        assert tile.height_m(i) == pytest.approx(want, abs=0.5 * step + 2e-3)
    assert compared > 50
    z = record["imagery"]["max_zoom"]
    x, y, east, north = tile_at(z, -30.0, 140.0)
    pixel = read_png(out / "imagery" / f"{z}/{x}/{y}.png")[
        :, int((1 - north) * 256), int(east * 256)
    ]
    assert [int(v) for v in pixel] == [77, 77, 77, 255]
    # On the root tiles only pixels at the raster may hold anything: 0.7 deg each, so at most
    # the few that touch its 0.12 deg.
    for root in (0, 1):
        assert (read_png(out / "imagery" / f"0/{root}/0.png")[3] > 0).sum() <= 4
        assert (read_png(out / "coverage" / f"0/{root}/0.png")[3] == 0).sum() <= 4
