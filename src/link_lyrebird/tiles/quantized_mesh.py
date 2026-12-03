"""Terrain tiles in the quantized-mesh-1.0 format.

Written from the published format description (CesiumGS/quantized-mesh,
README.md and SPECIFICATION.md, read 2026-12-03); no code is taken from it. All
numbers are little-endian. A tile is a regular grid of GRID x GRID vertices.

Heights are metres above the WGS 84 ellipsoid, as in the rest of the tool. They
are stored in 32767 steps between the tile's lowest and highest vertex, so a
stored height is within half a step of the one given.
"""

from __future__ import annotations

import math
import struct

import numpy as np
import numpy.typing as npt

from link_lyrebird.geometry.ellipsoid import WGS84
from link_lyrebird.geometry.frames import geodetic_to_ecef
from link_lyrebird.tiles.scheme import Bounds

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]

GRID = 65
"""Vertices along a side (so 64 intervals)."""
QUANTA = 32767


def grid_quanta() -> IntArray:
    """The u (or v) value of each grid line, 0 at the west (south) edge to 32767."""
    return np.rint(np.arange(GRID) * QUANTA / (GRID - 1)).astype(np.int64)


def grid_positions_rad(bounds: Bounds) -> tuple[FloatArray, FloatArray]:
    """(lat_rad, lon_rad), each (GRID, GRID), rows from the south and columns from the west.

    Where the stored u and v place each vertex, so a height is sampled exactly
    where a client draws it.
    """
    f = grid_quanta() / QUANTA
    lat = np.radians(bounds.south_deg + f * (bounds.north_deg - bounds.south_deg))
    lon = np.radians(bounds.west_deg + f * (bounds.east_deg - bounds.west_deg))
    lat_grid, lon_grid = np.meshgrid(lat, lon, indexing="ij")
    return lat_grid, lon_grid


def _zigzag_deltas(values: IntArray) -> bytes:
    delta = np.diff(values, prepend=0)
    return np.where(delta >= 0, 2 * delta, -2 * delta - 1).astype("<u2").tobytes()


def _grid_triangles() -> IntArray:
    """Vertex numbers (row x GRID + column), anticlockwise seen from above."""
    row, col = np.meshgrid(np.arange(GRID - 1), np.arange(GRID - 1), indexing="ij")
    sw = (row * GRID + col).ravel()
    se, nw, ne = sw + 1, sw + GRID, sw + GRID + 1
    return np.stack([sw, se, ne, sw, ne, nw], axis=1).ravel()


def _by_first_use(indices: IntArray) -> tuple[IntArray, IntArray]:
    """(order, indices renumbered): the encoding needs vertices numbered by first use."""
    vertices, first = np.unique(indices, return_index=True)
    order = vertices[np.argsort(first)]
    new = np.empty(GRID * GRID, dtype=np.int64)
    new[order] = np.arange(order.size)
    return order, new


_TRIANGLES = _grid_triangles()
_ORDER, _NEW = _by_first_use(_TRIANGLES)


def _high_water_codes(indices: IntArray) -> IntArray:
    """code = (vertices seen so far) - index, where a new vertex is always the next number."""
    seen_before = np.concatenate([[0], np.maximum.accumulate(indices)[:-1] + 1])
    return np.asarray(seen_before - indices, dtype=np.int64)


def horizon_occlusion_point(ecef_m: FloatArray, centre_m: FloatArray) -> FloatArray:
    """A point that is below the horizon only if every vertex is, in ellipsoid-scaled axes.

    Scaled by the semi-axes the ellipsoid is the unit sphere. Let d be the unit
    vector to the tile's centre, and a vertex be at distance m >= 1, at angle
    alpha from d. The tangent from the vertex touches the sphere at a further
    angle beta, cos(beta) = 1 / m. On the ray along d, that tangent is met at
    distance 1 / cos(alpha + beta), and the point must be at least as far. If
    alpha + beta reaches 90 degrees there is no such point (the two root tiles
    are 180 degrees wide); the result is then NaN, which CesiumJS never treats
    as occluded (EllipsoidalOccluder.js of release 1.140, read 2026-12-03: both
    of its comparisons are false for NaN).
    """
    axes = np.array([WGS84.a_m, WGS84.a_m, WGS84.b_m])
    scaled = ecef_m / axes
    m = np.linalg.norm(scaled, axis=1)
    centre = centre_m / axes
    length = float(np.linalg.norm(centre))
    if length < 1e-6:
        return np.full(3, np.nan)
    d = centre / length
    alpha = np.arccos(np.clip(scaled @ d / m, -1.0, 1.0))
    beta = np.arccos(1.0 / np.maximum(m, 1.0))
    widest = float((alpha + beta).max())
    if widest >= math.pi / 2 - 1e-6:
        return np.full(3, np.nan)
    return np.asarray(d / math.cos(widest), dtype=np.float64)


def encode_tile(bounds: Bounds, height_m: FloatArray) -> bytes:
    """One tile, not yet compressed.

    ``height_m``: (GRID, GRID) finite ellipsoidal heights at
    :func:`grid_positions_rad`, rows from the south.
    """
    if height_m.shape != (GRID, GRID) or not np.isfinite(height_m).all():
        raise ValueError("a tile needs a full grid of finite heights")
    lat, lon = grid_positions_rad(bounds)
    ecef = geodetic_to_ecef(lat, lon, height_m).reshape(-1, 3)
    middle = geodetic_to_ecef(
        math.radians((bounds.south_deg + bounds.north_deg) / 2),
        math.radians((bounds.west_deg + bounds.east_deg) / 2),
        (float(height_m.min()) + float(height_m.max())) / 2,
    )
    sphere_centre = (ecef.min(axis=0) + ecef.max(axis=0)) / 2
    radius = float(np.linalg.norm(ecef - sphere_centre, axis=1).max())
    # Stored as float32, rounded outward so that every height lies between them.
    low, high = np.float32(height_m.min()), np.float32(height_m.max())
    if float(low) > height_m.min():
        low = np.nextafter(low, np.float32(-np.inf))
    if float(high) < height_m.max():
        high = np.nextafter(high, np.float32(np.inf))
    spread = float(high) - float(low)
    fraction = (height_m - float(low)) / spread if spread > 0 else np.zeros_like(height_m)
    quanta = grid_quanta()
    v, u = np.meshgrid(quanta, quanta, indexing="ij")
    h = np.rint(fraction * QUANTA).astype(np.int64)
    out = struct.pack(
        "<3d2f7d",
        *middle,
        float(low),
        float(high),
        *sphere_centre,
        radius,
        *horizon_occlusion_point(ecef, middle),
    )
    out += struct.pack("<I", GRID * GRID)
    for values in (u, v, h):
        out += _zigzag_deltas(values.ravel()[_ORDER])
    # 92 bytes of header and count, then 3 x 2 bytes per vertex: already 2-byte aligned.
    out += struct.pack("<I", _TRIANGLES.size // 3)
    out += _high_water_codes(_NEW[_TRIANGLES]).astype("<u2").tobytes()
    number = np.arange(GRID * GRID).reshape(GRID, GRID)
    for edge in (number[:, 0], number[0, :], number[:, -1], number[-1, :]):  # W, S, E, N
        out += struct.pack("<I", GRID) + _NEW[edge].astype("<u2").tobytes()
    return out
