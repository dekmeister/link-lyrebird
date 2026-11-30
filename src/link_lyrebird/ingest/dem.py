"""Digital elevation models read through GDAL (design doc 7.1; decision 0017).

A DEM is a single-band raster (GeoTIFF is the reference format) in any CRS
with an EPSG code or a WKT definition. The scenario declares its vertical
datum and whether it is a surface model (DSM) or a bare-earth model (DTM).

Sampling (design doc 7.1):

- A query point is given in the internal frame (WGS 84 latitude and longitude,
  radians). It is taken to the DEM's geographic CRS with the datum rules of
  design doc 4.2 (:func:`link_lyrebird.geometry.datum.resolve_horizontal`),
  then projected to the raster's CRS by PROJ, then to pixel coordinates by the
  raster's affine transform.
- Heights are interpolated bilinearly between the four pixel centres around
  the point.
- A point whose four neighbours are not all valid data (nodata, NaN, or off
  the raster, including the half pixel between the outermost centres and the
  edge) has no height: the result is NaN. Missing terrain is never zero.
- The height is converted to ellipsoidal (WGS 84) with h = H + N when the
  DEM's datum is orthometric (design doc 4.3), using the scenario's geoid grid.

The whole band is read into memory once. Windowed reads and a tile cache are
the Stage 10 performance work (design doc 11.3).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import numpy.typing as npt
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError, ProjError

from link_lyrebird.geometry.datum import (
    ELLIPSOIDAL,
    WGS84_ELLIPSOIDAL,
    DatumError,
    GeoidGrid,
    HorizontalTransform,
    resolve_horizontal,
)
from link_lyrebird.geometry.ellipsoid import WGS84
from link_lyrebird.ingest.gis import offline_env, require_local_path

FloatArray = npt.NDArray[np.float64]


class TerrainError(ValueError):
    """A DEM or building file cannot be used; the message names the file and why."""


@dataclass(frozen=True)
class DemInfo:
    """What a run records about a DEM (design doc 13.1)."""

    path: Path
    crs: str
    crs_name: str
    vertical_datum: str
    kind: Literal["DSM", "DTM"]
    width: int
    height: int
    pixel_size: tuple[float, float]
    """(x, y) pixel size in the raster CRS's units (degrees or metres)."""
    horizontal_operation: str
    geoid_grid: Path | None


class DemReader:
    """A DEM held in memory, sampled at internal-frame positions.

    Construct with :func:`open_dem`.
    """

    def __init__(
        self,
        info: DemInfo,
        values: FloatArray,
        valid: npt.NDArray[np.bool_],
        inverse_affine: tuple[float, float, float, float, float, float],
        horizontal: HorizontalTransform,
        to_raster: Transformer | None,
        geoid: GeoidGrid | None,
        geographic_raster: bool,
    ) -> None:
        self.info = info
        self._values = values
        self._valid = valid
        self._inv = inverse_affine
        self._horizontal = horizontal
        self._to_raster = to_raster
        self._geoid = geoid
        self._geographic = geographic_raster

    def _raster_xy(self, lat_rad: FloatArray, lon_rad: FloatArray) -> tuple[FloatArray, FloatArray]:
        lat_src, lon_src = self._horizontal.inverse(lat_rad, lon_rad)
        lon_deg, lat_deg = np.degrees(lon_src), np.degrees(lat_src)
        if self._to_raster is None:
            return lon_deg, lat_deg
        try:
            x, y = self._to_raster.transform(lon_deg, lat_deg, errcheck=True)
        except ProjError as exc:
            raise TerrainError(f"DEM {self.info.path}: cannot project a point: {exc}") from exc
        return np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)

    def native_height_m(self, lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike) -> FloatArray:
        """The DEM's own height value (its declared datum) at each point; NaN where missing."""
        lat, lon = np.broadcast_arrays(
            np.asarray(lat_rad, dtype=np.float64), np.asarray(lon_rad, dtype=np.float64)
        )
        shape = lat.shape
        x, y = self._raster_xy(lat.ravel(), lon.ravel())
        a, b, c, d, e, f = self._inv
        # Fractional pixel coordinates; pixel (r, c) has its centre at (c + 0.5, r + 0.5).
        col = a * x + b * y + c - 0.5
        row = d * x + e * y + f - 0.5
        rows, cols = self._values.shape
        out = np.full(col.shape, np.nan)
        if cols < 2 or rows < 2:
            return out.reshape(shape)
        # Inside the rectangle of pixel centres (edges included); the cell is clipped so a
        # point on the last centre line uses the last cell with weight 1 on its far side.
        inside = (col >= 0) & (col <= cols - 1) & (row >= 0) & (row <= rows - 1)
        idx = np.flatnonzero(inside)
        if idx.size:
            ci = np.clip(np.floor(col[idx]), 0, cols - 2).astype(np.intp)
            ri = np.clip(np.floor(row[idx]), 0, rows - 2).astype(np.intp)
            tx = col[idx] - ci
            ty = row[idx] - ri
            v = self._values
            ok = (
                self._valid[ri, ci]
                & self._valid[ri, ci + 1]
                & self._valid[ri + 1, ci]
                & self._valid[ri + 1, ci + 1]
            )
            z = (
                v[ri, ci] * (1 - tx) * (1 - ty)
                + v[ri, ci + 1] * tx * (1 - ty)
                + v[ri + 1, ci] * (1 - tx) * ty
                + v[ri + 1, ci + 1] * tx * ty
            )
            out[idx] = np.where(ok, z, np.nan)
        return out.reshape(shape)

    def ellipsoidal_height_m(self, lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike) -> FloatArray:
        """Terrain (or surface) height above the WGS 84 ellipsoid; NaN where missing.

        Raises:
            TerrainError: the geoid grid does not cover a point that has a height.
        """
        native = self.native_height_m(lat_rad, lon_rad)
        if self._geoid is None:
            return native
        lat, lon = np.broadcast_arrays(
            np.asarray(lat_rad, dtype=np.float64), np.asarray(lon_rad, dtype=np.float64)
        )
        out = np.full(native.shape, np.nan)
        have = ~np.isnan(native)
        if np.any(have):
            try:
                out[have] = self._geoid.orthometric_to_ellipsoidal(
                    lat[have], lon[have], native[have]
                )
            except DatumError as exc:
                raise TerrainError(f"DEM {self.info.path}: {exc}") from exc
        return out

    def spacing_m(self, lat_rad: float) -> float:
        """The DEM's native sample spacing near ``lat_rad``: the smaller pixel side, metres.

        For a geographic raster the pixel sides are converted with the WGS 84
        meridian and prime-vertical radii at that latitude; a projected
        raster's pixel size is taken as metres (its CRS unit; checked at open).
        """
        px, py = self.info.pixel_size
        if not self._geographic:
            return min(px, py)
        dy = math.radians(py) * WGS84.meridian_radius_m(lat_rad)
        dx = math.radians(px) * WGS84.prime_vertical_radius_m(lat_rad) * math.cos(lat_rad)
        return min(dx, dy)


def open_dem(
    path: Path,
    vertical_datum: str,
    kind: Literal["DSM", "DTM"],
    geoid_grids: Mapping[str, Path],
) -> DemReader:
    """Open a DEM and read its first band (design doc 7.1).

    Raises:
        TerrainError: the file cannot be read, is not north-up, has no CRS, its
            CRS has no usable transformation to WGS 84, a projected CRS is not
            in metres, or an orthometric datum has no geoid grid.
    """
    import rasterio
    from rasterio.errors import RasterioError

    local = require_local_path(path)
    try:
        with offline_env(), rasterio.open(local) as dataset:
            if dataset.count < 1:
                raise TerrainError(f"DEM {local}: no raster band")
            if dataset.crs is None:
                raise TerrainError(f"DEM {local}: no CRS; a DEM must declare its horizontal CRS")
            wkt = dataset.crs.to_wkt()
            transform = dataset.transform
            band = dataset.read(1).astype(np.float64)
            nodata = dataset.nodata
            width, height = dataset.width, dataset.height
    except RasterioError as exc:
        raise TerrainError(f"DEM {local}: cannot read it: {exc}") from exc
    if transform.b != 0.0 or transform.d != 0.0 or not transform.a > 0 or not transform.e < 0:
        raise TerrainError(f"DEM {local}: the raster is rotated or not north-up; warp it first")
    try:
        crs = CRS.from_wkt(wkt)
    except CRSError as exc:
        raise TerrainError(f"DEM {local}: its CRS is not understood: {exc}") from exc
    if crs.is_compound or crs.is_vertical:
        raise TerrainError(
            f"DEM {local}: a compound or vertical CRS is not accepted; the vertical datum is "
            "declared in the scenario (dem.vertical_datum)"
        )
    geodetic = crs.geodetic_crs
    if geodetic is None:
        raise TerrainError(f"DEM {local}: its CRS has no geodetic datum")
    try:
        # An authority code keeps the datum's identifier, which WKT export can drop.
        authority = geodetic.to_authority()
        code = ":".join(authority) if authority else geodetic.to_wkt()
        horizontal = resolve_horizontal(code)
    except DatumError as exc:
        raise TerrainError(f"DEM {local}: {exc}") from exc
    geographic = crs.is_geographic
    to_raster: Transformer | None = None
    if not geographic:
        units = {axis.unit_name for axis in crs.axis_info}
        if units != {"metre"}:
            raise TerrainError(f"DEM {local}: projected CRS units are {sorted(units)}, not metres")
        to_raster = Transformer.from_crs(geodetic, crs, always_xy=True)
    valid = ~np.isnan(band)
    if nodata is not None and not math.isnan(nodata):
        valid &= band != nodata
    geoid: GeoidGrid | None = None
    if vertical_datum not in (WGS84_ELLIPSOIDAL, ELLIPSOIDAL):
        grid = geoid_grids.get(vertical_datum)
        if grid is None:
            raise TerrainError(
                f"DEM {local}: vertical datum {vertical_datum!r} is orthometric and needs a "
                "geoid grid in environment.geoid_grids"
            )
        geoid = GeoidGrid(grid, vertical_datum)
    elif vertical_datum == WGS84_ELLIPSOIDAL and not horizontal.is_identity:
        raise TerrainError(
            f"DEM {local}: vertical datum {WGS84_ELLIPSOIDAL!r} needs a WGS 84-equivalent CRS; "
            f"use {ELLIPSOIDAL!r} for heights above the CRS's own ellipsoid"
        )
    inv = ~transform
    info = DemInfo(
        path=local,
        crs=crs.to_string(),
        crs_name=crs.name,
        vertical_datum=vertical_datum,
        kind=kind,
        width=width,
        height=height,
        pixel_size=(float(transform.a), float(-transform.e)),
        horizontal_operation=horizontal.operation,
        geoid_grid=None if geoid is None else geoid.path,
    )
    return DemReader(
        info,
        band,
        valid,
        (inv.a, inv.b, inv.c, inv.d, inv.e, inv.f),
        horizontal,
        to_raster,
        geoid,
        geographic,
    )
