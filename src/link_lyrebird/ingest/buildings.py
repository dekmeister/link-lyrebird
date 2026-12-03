"""Building footprints merged into path profiles (design doc 7.4; decision 0019).

Buildings are extruded footprints read through GDAL (pyogrio) from GeoPackage
or GeoJSON. Each feature is a polygon or multipolygon with a height
attribute (named in the scenario, metres), which is either a height above
ground or an absolute top height in a declared vertical datum.

Merging into a profile (owner's rule, decision 0019):

- ``add``: inside a footprint the profile height is the DEM height plus the
  building's height above ground. On a DSM that counts the building twice;
  choosing ``add`` accepts that.
- ``replace`` with heights above ground: for each run of consecutive profile
  points inside footprints, the ground is the lower DEM height at the profile
  points just before and just after the run (outside every footprint, so
  ground even on a DSM), and the profile height in the run is that ground plus
  the building's height. If the run reaches a profile end, the one available
  side is used.
- ``replace`` with absolute tops: the profile height is the top, converted to
  ellipsoidal height. (``add`` with absolute tops is refused by the schema.)
- Overlapping footprints: the highest result is used.
- The two end points of a profile are never raised: they are the ground under
  the antennas (ITU-R P.526-16 section 4.5: "the first and last points of
  this profile ... must give terrain height underneath the two antennas").

Point-in-polygon tests are made in the file's own CRS with the even-odd rule
over every ring, so holes are respected. Missing DEM heights stay missing.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import numpy.typing as npt

from link_lyrebird.geometry.datum import ELLIPSOIDAL, WGS84_ELLIPSOIDAL, DatumError, GeoidGrid
from link_lyrebird.ingest.dem import TerrainError
from link_lyrebird.ingest.gis import require_local_path
from link_lyrebird.ingest.source_crs import SourceCrs, SourceCrsError, source_crs, to_internal

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

Ring = npt.NDArray[np.float64]
"""(k, 2) vertices of a closed ring in the file's CRS (x, y)."""


# --------------------------------------------------------------------------
# Well-known binary (OGC 06-103r4, section 8.2)
# --------------------------------------------------------------------------

_POLYGON, _MULTIPOLYGON = 3, 6


def _geometry_type(raw: int) -> tuple[int, int]:
    """(base type, coordinate count) from an ISO or EWKB geometry type code."""
    ewkb_z, ewkb_m = 0x80000000, 0x40000000
    dims = 2 + bool(raw & ewkb_z) + bool(raw & ewkb_m)
    raw &= ~(ewkb_z | ewkb_m | 0x20000000)  # 0x20000000: EWKB SRID flag
    iso, base = divmod(raw, 1000)
    dims += {0: 0, 1: 1, 2: 1, 3: 2}.get(iso, 0)
    return base, dims


def parse_polygons(wkb: bytes) -> list[list[Ring]]:
    """Polygons in a WKB Polygon or MultiPolygon, each a list of rings (exterior first).

    Z and M values are ignored (footprints are 2D). Raises ValueError for any
    other geometry type or a truncated record.
    """
    offset = 0

    def read(fmt: str, order: str) -> tuple[int | float, ...]:
        nonlocal offset
        size = struct.calcsize(order + fmt)
        if offset + size > len(wkb):
            raise ValueError("truncated WKB record")
        values = struct.unpack_from(order + fmt, wkb, offset)
        offset += size
        return values

    def header() -> tuple[str, int, int]:
        (byte_order,) = read("B", "<")
        order = "<" if byte_order == 1 else ">"
        (raw,) = read("I", order)
        base, dims = _geometry_type(int(raw))
        if int(raw) & 0x20000000:
            read("I", order)  # SRID
        return order, base, dims

    def polygon(order: str, dims: int) -> list[Ring]:
        (ring_count,) = read("I", order)
        rings: list[Ring] = []
        for _ in range(int(ring_count)):
            (points,) = read("I", order)
            coords = read(f"{int(points) * dims}d", order)
            rings.append(np.asarray(coords, dtype=np.float64).reshape(-1, dims)[:, :2])
        return rings

    order, base, dims = header()
    if base == _POLYGON:
        return [polygon(order, dims)]
    if base == _MULTIPOLYGON:
        (count,) = read("I", order)
        out = []
        for _ in range(int(count)):
            inner_order, inner_base, inner_dims = header()
            if inner_base != _POLYGON:
                raise ValueError(f"a MultiPolygon holds geometry type {inner_base}")
            out.append(polygon(inner_order, inner_dims))
        return out
    raise ValueError(f"geometry type {base} is not a Polygon or MultiPolygon")


def points_in_rings(x: FloatArray, y: FloatArray, rings: list[Ring]) -> BoolArray:
    """Even-odd rule over all rings: True for points inside (holes excluded)."""
    inside = np.zeros(x.shape, dtype=bool)
    for ring in rings:
        xs, ys = ring[:, 0], ring[:, 1]
        x1, y1 = xs[:-1], ys[:-1]
        x2, y2 = xs[1:], ys[1:]
        for a, b, c, d in zip(x1, y1, x2, y2, strict=True):
            crosses = (b > y) != (d > y)
            with np.errstate(divide="ignore", invalid="ignore"):
                x_at = a + (y - b) * (c - a) / (d - b)
            inside ^= crosses & (x < x_at)
    return inside


# --------------------------------------------------------------------------
# Building sets
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Footprint:
    polygons: list[list[Ring]]
    height_m: float
    bounds: tuple[float, float, float, float]
    """(xmin, ymin, xmax, ymax) in the file's CRS."""

    def contains(self, x: FloatArray, y: FloatArray) -> BoolArray:
        xmin, ymin, xmax, ymax = self.bounds
        out = np.zeros(x.shape, dtype=bool)
        near = (x >= xmin) & (x <= xmax) & (y >= ymin) & (y <= ymax)
        if not np.any(near):
            return out
        idx = np.flatnonzero(near)
        hit = np.zeros(idx.size, dtype=bool)
        for rings in self.polygons:
            hit |= points_in_rings(x[idx], y[idx], rings)
        out[idx] = hit
        return out


@dataclass(frozen=True)
class BuildingsInfo:
    path: Path
    crs: str
    features: int
    height_attribute: str
    height: Literal["above_ground", "absolute"]
    height_datum: str | None
    dem_rule: Literal["replace", "add"]


@dataclass(frozen=True)
class BuildingRing:
    """One ring of a footprint polygon; ring 0 is the exterior, the others are holes."""

    building: int
    polygon: int
    ring: int
    lat_rad: FloatArray
    lon_rad: FloatArray
    above_ground_m: float
    """NaN for absolute tops."""
    absolute_top_m: float
    """Ellipsoidal; NaN for heights above ground."""


class BuildingSet:
    """Footprints ready to merge into profiles (see the module docstring)."""

    def __init__(
        self,
        info: BuildingsInfo,
        crs: SourceCrs,
        footprints: list[Footprint],
        geoid: GeoidGrid | None,
    ) -> None:
        self.info = info
        self._crs = crs
        self._footprints = footprints
        self._geoid = geoid

    def _top_m(self, lat: FloatArray, lon: FloatArray, value: FloatArray) -> FloatArray:
        """Absolute top heights to ellipsoidal (h = H + N for an orthometric datum)."""
        if self._geoid is None:
            return value
        try:
            return self._geoid.orthometric_to_ellipsoidal(lat, lon, value)
        except DatumError as exc:
            raise TerrainError(f"buildings {self.info.path}: {exc}") from exc

    def merge(
        self, lat_rad: FloatArray, lon_rad: FloatArray, terrain_m: FloatArray
    ) -> tuple[FloatArray, BoolArray]:
        """Profile heights with buildings merged, and which points a building set."""
        n = terrain_m.size
        height = terrain_m.copy()
        building = np.zeros(n, dtype=bool)
        if n <= 2 or not self._footprints:
            return height, building
        lat, lon = lat_rad[1:-1], lon_rad[1:-1]  # the end points are never raised
        try:
            x, y = self._crs.xy(lat, lon)
        except SourceCrsError as exc:
            raise TerrainError(f"buildings {self.info.path}: {exc}") from exc
        value = np.full(lat.shape, -np.inf)  # the largest building value at each point
        for footprint in self._footprints:
            hit = footprint.contains(x, y)
            value[hit] = np.maximum(value[hit], footprint.height_m)
        inside = np.isfinite(value)
        if not np.any(inside):
            return height, building
        idx = np.flatnonzero(inside) + 1  # profile indices
        if self.info.height == "absolute":
            height[idx] = self._top_m(lat[inside], lon[inside], value[inside])
        elif self.info.dem_rule == "add":
            height[idx] = terrain_m[idx] + value[inside]
        else:
            full_value = np.full(n, np.nan)
            full_value[idx] = value[inside]
            height[idx] = self._replace_above_ground(terrain_m, idx, full_value)
        building[idx] = True
        return height, building

    def rings(self) -> list[BuildingRing]:
        """Every footprint ring in WGS 84, for display (decision 0025).

        ``absolute_top_m`` is the highest converted top over the polygon's exterior
        vertices, or NaN for heights above ground.
        """
        shapes = [
            (i, j, k, ring, footprint.height_m)
            for i, footprint in enumerate(self._footprints)
            for j, rings in enumerate(footprint.polygons)
            for k, ring in enumerate(rings)
            if len(ring)
        ]
        if not shapes:
            return []
        points = np.concatenate([s[3] for s in shapes])
        try:
            lat, lon = to_internal(self._crs, points[:, 0], points[:, 1])
        except SourceCrsError as exc:
            raise TerrainError(f"buildings {self.info.path}: {exc}") from exc
        out: list[BuildingRing] = []
        tops: dict[tuple[int, int], float] = {}
        at = 0
        for i, j, k, ring, value in shapes:
            part = slice(at, at + len(ring))
            at = part.stop
            if k == 0:
                tops[i, j] = (
                    float(self._top_m(lat[part], lon[part], np.full(len(ring), value)).max())
                    if self.info.height == "absolute"
                    else math.nan
                )
            above = value if self.info.height == "above_ground" else math.nan
            out.append(
                BuildingRing(i, j, k, lat[part], lon[part], above, tops.get((i, j), math.nan))
            )
        return out

    @staticmethod
    def _replace_above_ground(
        terrain: FloatArray, idx: npt.NDArray[np.intp], value: FloatArray
    ) -> FloatArray:
        """Ground from the points just outside each run, plus the building height."""
        out = np.empty(idx.size)
        # Runs of consecutive profile indices.
        breaks = np.flatnonzero(np.diff(idx) != 1) + 1
        start = 0
        for stop in [*breaks.tolist(), idx.size]:
            run = idx[start:stop]
            sides = [terrain[run[0] - 1]] if run[0] - 1 >= 0 else []
            if run[-1] + 1 < terrain.size:
                sides.append(terrain[run[-1] + 1])
            ground = min(sides) if sides and not any(math.isnan(s) for s in sides) else math.nan
            out[start:stop] = ground + value[run]
            start = stop
        return out


def open_buildings(
    path: Path,
    height_attribute: str,
    height: Literal["above_ground", "absolute"],
    height_datum: str | None,
    dem_rule: Literal["replace", "add"],
    geoid_grids: Mapping[str, Path],
) -> BuildingSet:
    """Read building footprints (design doc 7.4).

    Raises:
        TerrainError: the file cannot be read, has no CRS or an unusable one,
            lacks the height attribute, holds a geometry that is not a polygon,
            or a feature has a missing, non-finite or negative height.
    """
    from pyogrio.errors import DataLayerError, DataSourceError
    from pyogrio.raw import read

    local = require_local_path(path)
    try:
        meta, _, geometry, fields = read(str(local), columns=[height_attribute])
    except (DataSourceError, DataLayerError, OSError, ValueError) as exc:
        raise TerrainError(f"buildings {local}: cannot read it: {exc}") from exc
    names = [str(n) for n in meta["fields"]]
    if height_attribute not in names:
        raise TerrainError(
            f"buildings {local}: no attribute {height_attribute!r} "
            f"(has: {', '.join(names) or 'none'})"
        )
    if not meta.get("crs"):
        raise TerrainError(f"buildings {local}: no CRS; the file must declare its horizontal CRS")
    try:
        crs = source_crs(str(meta["crs"]))
    except SourceCrsError as exc:
        raise TerrainError(f"buildings {local}: {exc}") from exc
    heights = fields[names.index(height_attribute)]
    footprints: list[Footprint] = []
    for i, wkb in enumerate(geometry):
        value = heights[i]
        number = isinstance(value, (int, float, np.floating, np.integer))
        if not number or not math.isfinite(float(value)):
            raise TerrainError(
                f"buildings {local}: feature {i} has no usable {height_attribute!r} "
                f"({value!r}); missing heights are not assumed"
            )
        if height == "above_ground" and float(value) < 0.0:
            raise TerrainError(
                f"buildings {local}: feature {i} has a negative height above ground ({value})"
            )
        if wkb is None:
            raise TerrainError(f"buildings {local}: feature {i} has no geometry")
        try:
            polygons = parse_polygons(bytes(wkb))
        except ValueError as exc:
            raise TerrainError(f"buildings {local}: feature {i}: {exc}") from exc
        points = np.concatenate([ring for rings in polygons for ring in rings])
        bounds = (
            float(points[:, 0].min()),
            float(points[:, 1].min()),
            float(points[:, 0].max()),
            float(points[:, 1].max()),
        )
        footprints.append(Footprint(polygons, float(value), bounds))
    geoid: GeoidGrid | None = None
    if height == "absolute":
        assert height_datum is not None  # the schema requires it
        if height_datum not in (WGS84_ELLIPSOIDAL, ELLIPSOIDAL):
            grid = geoid_grids.get(height_datum)
            if grid is None:
                raise TerrainError(
                    f"buildings {local}: height_datum {height_datum!r} is orthometric and needs "
                    "a geoid grid in environment.geoid_grids"
                )
            geoid = GeoidGrid(grid, height_datum)
    info = BuildingsInfo(
        local, crs.describe(), len(footprints), height_attribute, height, height_datum, dem_rule
    )
    return BuildingSet(info, crs, footprints, geoid)
