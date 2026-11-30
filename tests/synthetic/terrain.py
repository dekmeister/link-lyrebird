"""Synthetic terrain and building fixtures for Stage 8 (PLAN.md, "Synthetic fixtures").

Writes small GeoTIFF DEMs and GeoPackage building files whose heights are known
by construction, so a test can state the expected profile without reading the
file back through the code under test.

Terrain is defined as a function of *geodetic* position (longitude, latitude in
degrees), so the same terrain can be written on a geographic grid (EPSG:4326)
and on a projected grid (for example EPSG:28353, MGA zone 53). A reader that
handles CRSs correctly returns the same height from both at the same place.

Ground truth, in metres, for the terrain functions:

* ``flat(h)``: ``h`` everywhere.
* ``ridge(lon0, half_width_deg, peak, base)``: a north-south ridge with a
  triangular cross-section, ``base + (peak - base) * max(0, 1 - |lon - lon0| /
  half_width_deg)``. Its crest is exactly on the meridian ``lon0`` and is
  ``peak`` high there.
* ``plateau(lon_min, lon_max, lat_min, lat_max, top, base)``: ``top`` inside the
  box, ``base`` outside, with a step edge.

Heights are written as float32 (the usual DEM storage), so a stored value
differs from the exact function value by at most half a float32 unit in the
last place: below 1e-4 m for heights under 1 000 m.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

NODATA = -9999.0

HeightFn = Callable[[NDArray[np.float64], NDArray[np.float64]], NDArray[np.float64]]
"""``(lon_deg, lat_deg) -> height_m`` for arrays of equal shape."""


def flat(height_m: float) -> HeightFn:
    """Constant terrain of ``height_m`` metres."""

    def fn(lon_deg: NDArray[np.float64], lat_deg: NDArray[np.float64]) -> NDArray[np.float64]:
        return np.full(np.shape(lon_deg), float(height_m))

    return fn


def ridge(lon0_deg: float, half_width_deg: float, peak_m: float, base_m: float = 0.0) -> HeightFn:
    """North-south triangular ridge; crest ``peak_m`` high on meridian ``lon0_deg``."""

    def fn(lon_deg: NDArray[np.float64], lat_deg: NDArray[np.float64]) -> NDArray[np.float64]:
        fraction = np.clip(1.0 - np.abs(lon_deg - lon0_deg) / half_width_deg, 0.0, None)
        return base_m + (peak_m - base_m) * fraction

    return fn


def plateau(
    lon_min_deg: float,
    lon_max_deg: float,
    lat_min_deg: float,
    lat_max_deg: float,
    top_m: float,
    base_m: float = 0.0,
) -> HeightFn:
    """A flat-topped block ``top_m`` high inside the box, ``base_m`` outside."""

    def fn(lon_deg: NDArray[np.float64], lat_deg: NDArray[np.float64]) -> NDArray[np.float64]:
        inside = (
            (lon_deg >= lon_min_deg)
            & (lon_deg <= lon_max_deg)
            & (lat_deg >= lat_min_deg)
            & (lat_deg <= lat_max_deg)
        )
        return np.where(inside, float(top_m), float(base_m))

    return fn


@dataclass(frozen=True)
class Box:
    """A longitude and latitude box in degrees (used to place nodata holes)."""

    lon_min_deg: float
    lon_max_deg: float
    lat_min_deg: float
    lat_max_deg: float

    def contains(
        self, lon_deg: NDArray[np.float64], lat_deg: NDArray[np.float64]
    ) -> NDArray[np.bool_]:
        return (
            (lon_deg >= self.lon_min_deg)
            & (lon_deg <= self.lon_max_deg)
            & (lat_deg >= self.lat_min_deg)
            & (lat_deg <= self.lat_max_deg)
        )


def _write(
    path: Path,
    values: NDArray[np.float64],
    transform: object,
    epsg: int,
    nodata_mask: NDArray[np.bool_],
) -> Path:
    import rasterio

    data = np.where(nodata_mask, NODATA, values).astype(np.float32)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=data.shape[0],
        width=data.shape[1],
        count=1,
        dtype="float32",
        crs=f"EPSG:{epsg}",
        transform=transform,
        nodata=NODATA,
    ) as dataset:
        dataset.write(data, 1)
    return path


def write_geographic_dem(
    path: Path,
    fn: HeightFn,
    *,
    west_deg: float,
    north_deg: float,
    step_deg: float,
    columns: int,
    rows: int,
    holes: Sequence[Box] = (),
) -> Path:
    """Write ``fn`` on an EPSG:4326 grid whose top-left corner is (``west_deg``, ``north_deg``).

    Pixel (row, column) holds ``fn`` at its centre, ``west + (column + 0.5) *
    step`` and ``north - (row + 0.5) * step``. Pixels whose centre is in a
    ``holes`` box hold nodata (-9999).
    """
    from rasterio.transform import from_origin

    column_index, row_index = np.meshgrid(np.arange(columns), np.arange(rows))
    lon = west_deg + (column_index + 0.5) * step_deg
    lat = north_deg - (row_index + 0.5) * step_deg
    mask = np.zeros(lon.shape, dtype=bool)
    for hole in holes:
        mask |= hole.contains(lon, lat)
    transform = from_origin(west_deg, north_deg, step_deg, step_deg)
    return _write(path, fn(lon, lat), transform, 4326, mask)


def write_projected_dem(
    path: Path,
    fn: HeightFn,
    *,
    epsg: int,
    west_m: float,
    north_m: float,
    step_m: float,
    columns: int,
    rows: int,
    holes: Sequence[Box] = (),
) -> Path:
    """Write ``fn`` on a projected grid (``epsg``), top-left corner (``west_m``, ``north_m``).

    Pixel centres are converted to longitude and latitude with PROJ before
    ``fn`` is evaluated, so the terrain is the same physical terrain as on a
    geographic grid. ``holes`` boxes are in degrees, as for the geographic grid.
    """
    import pyproj
    from rasterio.transform import from_origin

    column_index, row_index = np.meshgrid(np.arange(columns), np.arange(rows))
    easting = west_m + (column_index + 0.5) * step_m
    northing = north_m - (row_index + 0.5) * step_m
    to_geodetic = pyproj.Transformer.from_crs(epsg, 4326, always_xy=True)
    lon, lat = to_geodetic.transform(easting, northing)
    lon = np.asarray(lon, dtype=np.float64)
    lat = np.asarray(lat, dtype=np.float64)
    mask = np.zeros(lon.shape, dtype=bool)
    for hole in holes:
        mask |= hole.contains(lon, lat)
    transform = from_origin(west_m, north_m, step_m, step_m)
    return _write(path, fn(lon, lat), transform, epsg, mask)


@dataclass(frozen=True)
class Building:
    """A rectangular footprint (degrees) with a height attribute in metres."""

    lon_min_deg: float
    lon_max_deg: float
    lat_min_deg: float
    lat_max_deg: float
    height_m: float

    def ring(self) -> list[tuple[float, float]]:
        """Closed exterior ring, counter-clockwise, as (lon, lat) in degrees."""
        return [
            (self.lon_min_deg, self.lat_min_deg),
            (self.lon_max_deg, self.lat_min_deg),
            (self.lon_max_deg, self.lat_max_deg),
            (self.lon_min_deg, self.lat_max_deg),
            (self.lon_min_deg, self.lat_min_deg),
        ]


def polygon_wkb(ring: Sequence[tuple[float, float]]) -> bytes:
    """OGC well-known binary of a one-ring polygon (little-endian, 2D).

    Layout (OGC 06-103r4, section 8.2.6): byte order 1, geometry type 3
    (polygon), ring count, then for each ring its point count and the x, y
    doubles. Written here so the fixtures need no geometry library.
    """
    out = struct.pack("<BII", 1, 3, 1) + struct.pack("<I", len(ring))
    for x, y in ring:
        out += struct.pack("<dd", x, y)
    return out


def write_buildings_gpkg(path: Path, buildings: Sequence[Building], *, epsg: int = 4326) -> Path:
    """Write footprints to a GeoPackage layer with a ``height_m`` attribute (metres)."""
    from pyogrio.raw import write

    geometry = np.array([polygon_wkb(b.ring()) for b in buildings], dtype=object)
    heights = np.array([b.height_m for b in buildings], dtype=np.float64)
    write(
        str(path),
        geometry,
        [heights],
        ["height_m"],
        geometry_type="Polygon",
        crs=f"EPSG:{epsg}",
        driver="GPKG",
    )
    return path
