"""Windowed DEM reads and the tile cache (Stage 10; design doc 11.3).

The oracle is rasterio's own whole-band read of the same file: the cache must
return exactly those values, whatever the tile size, cache size or order.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from link_lyrebird.ingest.gis import offline_env
from link_lyrebird.ingest.raster_tiles import RasterReadError, RasterTiles

pytestmark = pytest.mark.req("CONV-11.3-01")


def _write(path: Path, data: np.ndarray, nodata: float | None) -> Path:
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(
        path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1], count=1,
        dtype=data.dtype, crs="EPSG:4326", transform=from_origin(140, -30, 0.001, 0.001),
        nodata=nodata,
    ) as dataset:  # fmt: skip
        dataset.write(data, 1)
    return path


def _whole(path: Path, nodata: float | None) -> tuple[np.ndarray, np.ndarray]:
    import rasterio

    with offline_env(), rasterio.open(path) as dataset:
        band = dataset.read(1).astype(np.float64)
    valid = ~np.isnan(band)
    if nodata is not None and not np.isnan(nodata):
        valid &= band != nodata
    return band, valid


@pytest.mark.reference
@pytest.mark.parametrize(
    ("dtype", "nodata"),
    [("float32", -9999.0), ("float64", np.nan), ("int16", -32768), ("int16", None)],
)
@pytest.mark.parametrize("cache_bytes", [1, 4_000, 10**9])
def test_pixels_equal_a_whole_band_read(
    tmp_path: Path, dtype: str, nodata: float | None, cache_bytes: int
) -> None:
    rng = np.random.default_rng(10)
    data = (rng.uniform(-500, 3000, (53, 71))).astype(dtype)
    if nodata is not None:
        data[rng.random(data.shape) < 0.1] = nodata
    path = _write(tmp_path / "dem ü.tif", data, nodata)
    band, valid = _whole(path, nodata)
    tiles = RasterTiles(path, data.shape, nodata, tile_pixels=16, cache_bytes=cache_bytes)
    for _ in range(5):
        r, c = rng.integers(0, 53, 400), rng.integers(0, 71, 400)
        got, ok = tiles.pixels(r, c)
        # Exact equality: the same stored numbers, converted to float64 the same way.
        assert np.array_equal(got, band[r, c], equal_nan=True)
        assert np.array_equal(ok, valid[r, c])


@pytest.mark.unit
def test_only_the_tiles_touched_are_read_and_recent_ones_are_kept(tmp_path: Path) -> None:
    data = np.arange(64 * 64, dtype=np.float32).reshape(64, 64)
    path = _write(tmp_path / "dem.tif", data, None)
    # A 16 x 16 float32 tile with its mask takes 256 x (4 + 1) = 1280 bytes; room for two.
    tiles = RasterTiles(path, data.shape, None, tile_pixels=16, cache_bytes=2 * 1280)

    def at(row: int, column: int) -> float:
        return float(tiles.pixels(np.array([row]), np.array([column]))[0][0])

    assert at(3, 5) == 3 * 64 + 5 and tiles.tiles_read == 1
    assert at(15, 15) == 15 * 64 + 15 and tiles.tiles_read == 1  # the same tile
    assert at(16, 15) == 16 * 64 + 15 and tiles.tiles_read == 2
    at(0, 0)  # the first tile is now the most recent
    assert at(40, 40) == 40 * 64 + 40 and tiles.tiles_read == 3  # drops the second tile
    at(0, 0)
    assert tiles.tiles_read == 3
    at(16, 15)
    assert tiles.tiles_read == 4
    assert tiles.cached_bytes == 2 * 1280


@pytest.mark.unit
def test_a_file_that_changes_shape_or_goes_away_is_an_error(tmp_path: Path) -> None:
    path = _write(tmp_path / "dem.tif", np.zeros((20, 20), dtype=np.float32), None)
    tiles = RasterTiles(path, (30, 20), None)
    with pytest.raises(RasterReadError, match="changed while it was in use"):
        tiles.pixels(np.array([0]), np.array([0]))
    path.unlink()  # nothing holds the file open, so this works on Windows too
    with pytest.raises(RasterReadError, match="cannot read it"):
        tiles.pixels(np.array([0]), np.array([0]))
