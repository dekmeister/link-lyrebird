"""Build the tile folder of a scenario (design doc 12.2; decision 0024).

Layout, with z, x, y as in :mod:`link_lyrebird.tiles.scheme`:

- ``terrain/layer.json`` and ``terrain/z/x/y.terrain`` (quantized-mesh-1.0, gzipped);
- ``coverage/z/x/y.png``: opaque black where the DEM has no height, transparent
  where it has one;
- ``imagery/z/x/y.png``: the scenario's image, transparent outside it;
- ``tiles.json``: what was made from which files. Written last, so a folder that
  has it is complete.

**Missing terrain.** A globe needs a surface everywhere, so a vertex with no DEM
height is drawn on the bare WGS 84 ellipsoid (height 0). This is an exception to
"missing is null" for display tiles only, and the coverage tiles exist so that
the viewer can mark those places. No analysis reads a tile.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from link_lyrebird import __version__
from link_lyrebird.geometry.datum import DatumError
from link_lyrebird.geometry.profile import HeightSampler
from link_lyrebird.ingest.dem import DemReader, TerrainError, open_dem
from link_lyrebird.ingest.gis import (
    RemotePathError,
    gdal_versions,
    offline_env,
    require_local_path,
)
from link_lyrebird.scenario.loader import Scenario
from link_lyrebird.tiles.quantized_mesh import GRID, encode_tile, grid_positions_rad
from link_lyrebird.tiles.scheme import Bounds, TileRange, covering, level_for, tile_bounds

FloatArray = npt.NDArray[np.float64]

PIXELS = 256
MAX_TILES = 100_000
"""Most tiles of one layer made without an explicit ``max_zoom``."""
MISSING_TERRAIN = (
    "no DEM height: drawn at height 0 on the bare WGS 84 ellipsoid, for display only; the "
    "coverage tiles are opaque there and a viewer must mark it"
)


class TilesError(ValueError):
    """Tiles cannot be made; the message names the file or folder and why."""


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(data)


def _json(value: object) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def png(rgba: npt.NDArray[np.uint8]) -> bytes:
    """A PNG of an array (4, rows, columns), through GDAL."""
    from rasterio.errors import NotGeoreferencedWarning
    from rasterio.io import MemoryFile

    with warnings.catch_warnings(), offline_env(), MemoryFile() as memory:
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with memory.open(
            driver="PNG", width=rgba.shape[2], height=rgba.shape[1], count=4, dtype="uint8"
        ) as dataset:
            dataset.write(rgba)
        return bytes(memory.read())


def _wgs84_bounds(path: Path) -> tuple[Bounds, float]:
    """A raster's extent in degrees, one pixel wider all round, and its pixel size in degrees.

    The extent only chooses which tiles to make; heights and colours are placed
    by the readers.
    """
    import rasterio
    from rasterio.errors import RasterioError
    from rasterio.warp import transform_bounds

    try:
        with offline_env(), rasterio.open(path) as dataset:
            if dataset.crs is None:
                raise TilesError(f"{path}: no CRS")
            west, south, east, north = transform_bounds(dataset.crs, "EPSG:4326", *dataset.bounds)
            rows, columns = dataset.height, dataset.width
    except RasterioError as exc:
        raise TilesError(f"{path}: cannot read it: {exc}") from exc
    if west > east:
        raise TilesError(f"{path}: a raster that crosses the antimeridian is not supported")
    dx, dy = (east - west) / columns, (north - south) / rows
    return Bounds(west - dx, south - dy, east + dx, north + dy), min(dx, dy)


def _levels(bounds: Bounds, native: int, max_zoom: int | None, path: Path) -> list[TileRange]:
    top = native if max_zoom is None else min(native, max_zoom)
    levels = [covering(bounds, z) for z in range(top + 1)]
    total = sum(level.count for level in levels)
    if max_zoom is None and total > MAX_TILES:
        raise TilesError(
            f"{path}: full detail (zoom {native}) needs {total} tiles; choose --max-zoom"
        )
    return levels


def _pixel_centres_rad(
    bounds: Bounds,
) -> tuple[FloatArray, FloatArray]:
    """(lat, lon) of a tile's pixel centres, rows from the north as in an image."""
    f = (np.arange(PIXELS) + 0.5) / PIXELS
    lat = np.radians(bounds.north_deg - f * (bounds.north_deg - bounds.south_deg))
    lon = np.radians(bounds.west_deg + f * (bounds.east_deg - bounds.west_deg))
    lat_grid, lon_grid = np.meshgrid(lat, lon, indexing="ij")
    return lat_grid, lon_grid


def _inside(bounds: Bounds, lat_rad: FloatArray, lon_rad: FloatArray) -> npt.NDArray[np.bool_]:
    lat, lon = np.degrees(lat_rad), np.degrees(lon_rad)
    return np.asarray(
        (lat >= bounds.south_deg)
        & (lat <= bounds.north_deg)
        & (lon >= bounds.west_deg)
        & (lon <= bounds.east_deg)
    )


def _sample(
    sampler: HeightSampler, bounds: Bounds, lat_rad: FloatArray, lon_rad: FloatArray
) -> FloatArray:
    """Heights inside the raster's extent; NaN outside it.

    Low zoom levels reach around the globe, where a projected DEM's CRS is not
    defined, so those points are never given to PROJ.
    """
    out = np.full(lat_rad.shape, np.nan)
    inside = _inside(bounds, lat_rad, lon_rad)
    if inside.any():
        out[inside] = sampler(lat_rad[inside], lon_rad[inside])
    return out


def _terrain(dem: DemReader, out: Path, max_zoom: int | None) -> dict[str, Any]:
    bounds, spacing_deg = _wgs84_bounds(dem.info.path)
    levels = _levels(bounds, level_for(spacing_deg, GRID - 1), max_zoom, dem.info.path)
    for z, level in enumerate(levels):
        for x, y in level.tiles():
            tile = tile_bounds(z, x, y)
            height = _sample(dem.ellipsoidal_height_m, bounds, *grid_positions_rad(tile))
            data = encode_tile(tile, np.where(np.isnan(height), 0.0, height))
            # A fixed time, so the same inputs give the same bytes.
            _write(out / "terrain" / f"{z}/{x}/{y}.terrain", gzip.compress(data, 9, mtime=0))
            missing = np.isnan(_sample(dem.native_height_m, bounds, *_pixel_centres_rad(tile)))
            mask = np.zeros((4, PIXELS, PIXELS), dtype=np.uint8)
            mask[3] = np.where(missing, 255, 0)
            _write(out / "coverage" / f"{z}/{x}/{y}.png", png(mask))
    layer = {
        "tilejson": "2.1.0",
        "name": "link-lyrebird display terrain",
        "version": "1.0.0",
        "format": "quantized-mesh-1.0",
        "projection": "EPSG:4326",
        "scheme": "tms",
        "tiles": ["{z}/{x}/{y}.terrain"],
        "bounds": [-180, -90, 180, 90],
        "minzoom": 0,
        "maxzoom": len(levels) - 1,
        "available": [
            [
                {
                    "startX": level.first_x,
                    "startY": level.first_y,
                    "endX": level.last_x,
                    "endY": level.last_y,
                }
            ]
            for level in levels
        ],
    }
    _write(out / "terrain" / "layer.json", _json(layer))
    return {
        **_source(dem.info.path),
        "vertical_datum": dem.info.vertical_datum,
        "kind": dem.info.kind,
        "geoid_grid": None if dem.info.geoid_grid is None else _source(dem.info.geoid_grid),
        "heights": "above the WGS 84 ellipsoid, sampled from the DEM at each vertex (bilinear, "
        "not averaged), so low zoom levels can miss narrow peaks; for display only",
        "missing_terrain": MISSING_TERRAIN,
        "max_zoom": len(levels) - 1,
        "bounds_deg": [bounds.west_deg, bounds.south_deg, bounds.east_deg, bounds.north_deg],
    }


def _imagery(path: Path, out: Path, max_zoom: int | None) -> dict[str, Any]:
    import rasterio
    from rasterio.enums import ColorInterp, Resampling
    from rasterio.errors import RasterioError
    from rasterio.transform import from_bounds
    from rasterio.vrt import WarpedVRT

    bounds, pixel_deg = _wgs84_bounds(path)
    levels = _levels(bounds, level_for(pixel_deg, PIXELS), max_zoom, path)
    try:
        with offline_env(), rasterio.open(path) as dataset:
            if set(dataset.dtypes) != {"uint8"} or dataset.count not in (1, 3, 4):
                raise TilesError(
                    f"{path}: imagery must be 8-bit with 1 (grey), 3 (RGB) or 4 (RGBA) bands"
                )
            if dataset.colorinterp[0] is ColorInterp.palette:
                raise TilesError(f"{path}: imagery with a colour palette is not supported")
            for z, level in enumerate(levels):
                for x, y in level.tiles():
                    b = tile_bounds(z, x, y)
                    # A virtual raster on the tile's own grid reads only the pixels it needs.
                    with WarpedVRT(
                        dataset,
                        crs="EPSG:4326",
                        transform=from_bounds(
                            b.west_deg, b.south_deg, b.east_deg, b.north_deg, PIXELS, PIXELS
                        ),
                        width=PIXELS,
                        height=PIXELS,
                        resampling=Resampling.nearest,
                        add_alpha=dataset.count != 4,
                    ) as warped:
                        bands = warped.read()
                    rgba = bands if len(bands) == 4 else bands[[0, 0, 0, 1]]
                    # Far from a projected image its CRS can give a position inside it.
                    rgba[:, ~_inside(bounds, *_pixel_centres_rad(b))] = 0
                    _write(out / "imagery" / f"{z}/{x}/{y}.png", png(rgba))
    except RasterioError as exc:
        raise TilesError(f"{path}: cannot read it: {exc}") from exc
    return {
        **_source(path),
        "resampling": "nearest pixel",
        "max_zoom": len(levels) - 1,
        "bounds_deg": [bounds.west_deg, bounds.south_deg, bounds.east_deg, bounds.north_deg],
    }


def _source(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        return {"path": str(path), "sha256": hashlib.file_digest(handle, "sha256").hexdigest()}


def build_tiles(scenario: Scenario, out: Path, max_zoom: int | None = None) -> dict[str, Any]:
    """Make the tiles of a scenario's DEM and imagery in a new folder; returns ``tiles.json``.

    ``max_zoom`` limits the detail; by default it is that of the source files.
    """
    environment = scenario.document.environment
    if environment.dem is None and environment.imagery is None:
        raise TilesError(f"{scenario.source}: no environment.dem or environment.imagery to tile")
    if max_zoom is not None and not 0 <= max_zoom <= 22:
        raise TilesError(f"--max-zoom must be 0 to 22, got {max_zoom}")
    try:
        dem = None
        if environment.dem is not None:
            d = environment.dem
            dem = open_dem(d.path, d.vertical_datum, d.kind, environment.geoid_grids)
        image = None
        if environment.imagery is not None:
            image = require_local_path(environment.imagery.path)
            if not image.is_file():
                raise TilesError(f"{image}: no such file")
        try:
            out.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            raise TilesError(f"{out}: already exists; tiles are never overwritten") from None
        record: dict[str, Any] = {
            "tiles_version": 1,
            "link_lyrebird": __version__,
            "gdal": gdal_versions().rasterio_gdal,
            "tiling": "EPSG:4326, TMS: y counts north from latitude -90, two root tiles",
            "terrain": None if dem is None else _terrain(dem, out, max_zoom),
            "imagery": None if image is None else _imagery(image, out, max_zoom),
        }
    except (TerrainError, RemotePathError, DatumError) as exc:
        raise TilesError(str(exc)) from exc
    _write(out / "tiles.json", _json(record))
    return record
