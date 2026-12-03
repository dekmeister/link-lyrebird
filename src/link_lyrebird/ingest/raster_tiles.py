"""Windowed reads of one raster band with an in-memory tile cache (design doc 11.3).

A band is split into square tiles of ``TILE_PIXELS``. Pixels are asked for by
row and column; only the tiles that hold them are read, and the most recently
used tiles are kept, up to a byte limit. The values are exactly those of a
whole-band read, so the cache changes speed and memory and nothing else.

The file is opened for each batch of missing tiles and closed again, so
nothing holds it open between reads (an open file cannot be moved or deleted
on Windows) and a reader needs no closing.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt

from link_lyrebird.ingest.gis import offline_env

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.intp]

TILE_PIXELS = 256
CACHE_BYTES = 64 * 1024 * 1024
"""Most memory one reader's tiles may take, per process (at least one tile is kept)."""


class RasterReadError(ValueError):
    """A tile could not be read; the message names the file."""


@dataclass(frozen=True)
class _Tile:
    values: npt.NDArray[np.generic]
    """In the file's own data type, which converts to float64 exactly."""
    valid: BoolArray

    @property
    def size_bytes(self) -> int:
        return int(self.values.nbytes + self.valid.nbytes)


class RasterTiles:
    """Band 1 of a raster, read tile by tile."""

    def __init__(
        self,
        path: Path,
        shape: tuple[int, int],
        nodata: float | None,
        *,
        tile_pixels: int = TILE_PIXELS,
        cache_bytes: int = CACHE_BYTES,
    ) -> None:
        self.path = path
        self.shape = shape
        """(rows, columns)."""
        self._nodata = None if nodata is None or np.isnan(nodata) else float(nodata)
        self._side = tile_pixels
        self._limit_bytes = cache_bytes
        self._tiles: OrderedDict[tuple[int, int], _Tile] = OrderedDict()
        self.cached_bytes = 0
        self.tiles_read = 0

    def _read(self, keys: list[tuple[int, int]]) -> dict[tuple[int, int], _Tile]:
        import rasterio
        from rasterio.errors import RasterioError
        from rasterio.windows import Window

        out: dict[tuple[int, int], _Tile] = {}
        try:
            with offline_env(), rasterio.open(self.path) as dataset:
                if (dataset.height, dataset.width) != self.shape:
                    raise RasterReadError(f"{self.path}: the file changed while it was in use")
                for row, col in keys:
                    top, left = row * self._side, col * self._side
                    window = Window(
                        left,
                        top,
                        min(self._side, self.shape[1] - left),
                        min(self._side, self.shape[0] - top),
                    )
                    values = dataset.read(1, window=window)
                    as_float = values.astype(np.float64)
                    valid = ~np.isnan(as_float)
                    if self._nodata is not None:
                        valid &= as_float != self._nodata
                    out[(row, col)] = _Tile(values, valid)
        except RasterioError as exc:
            raise RasterReadError(f"{self.path}: cannot read it: {exc}") from exc
        self.tiles_read += len(keys)
        return out

    def _keep(self, key: tuple[int, int], tile: _Tile) -> None:
        self._tiles[key] = tile
        self.cached_bytes += tile.size_bytes
        while self.cached_bytes > self._limit_bytes and len(self._tiles) > 1:
            _, old = self._tiles.popitem(last=False)
            self.cached_bytes -= old.size_bytes

    def pixels(self, rows: IntArray, columns: IntArray) -> tuple[FloatArray, BoolArray]:
        """Values (float64) and validity of pixels, which must lie inside the raster."""
        tile_rows, tile_cols = rows // self._side, columns // self._side
        across = self.shape[1] // self._side + 1
        numbers, which = np.unique(tile_rows * across + tile_cols, return_inverse=True)
        values = np.empty(rows.shape, dtype=np.float64)
        valid = np.empty(rows.shape, dtype=bool)
        keys = [(int(n) // across, int(n) % across) for n in numbers]
        # Read what is missing a few tiles at a time, so one request larger than the cache
        # still keeps to about the cache's size.
        batch = 16
        for start in range(0, len(keys), batch):
            part = keys[start : start + batch]
            missing = [key for key in part if key not in self._tiles]
            fresh = self._read(missing) if missing else {}
            for offset, key in enumerate(part):
                tile = fresh.get(key)
                if tile is None:
                    tile = self._tiles[key]
                    self._tiles.move_to_end(key)
                at = np.flatnonzero(which == start + offset)
                r = rows[at] - key[0] * self._side
                c = columns[at] - key[1] * self._side
                values[at] = tile.values[r, c]
                valid[at] = tile.valid[r, c]
            for key, tile in fresh.items():
                self._keep(key, tile)
        return values, valid
