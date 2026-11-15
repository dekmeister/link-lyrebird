"""Synthetic geoid grids in NOAA GTX format, for tests that need a known N.

GTX layout (NOAA VDatum; read by PROJ): a 40-byte big-endian header of four
float64 values (south latitude, west longitude, latitude step, longitude
step, all in degrees) and two int32 values (rows, columns), followed by
rows x columns float32 values, row by row from the south.

A grid whose values are a linear function of latitude and longitude is
reproduced exactly by bilinear interpolation, so h = H + N is known in
closed form at every point inside it.
"""

from __future__ import annotations

import struct
from collections.abc import Callable
from pathlib import Path

import numpy as np


def write_gtx(
    path: Path,
    south_deg: float,
    west_deg: float,
    step_deg: float,
    rows: int,
    cols: int,
    undulation: Callable[[np.ndarray, np.ndarray], np.ndarray],
) -> Path:
    """Write a GTX grid with N = undulation(lat_deg, lon_deg) at each node."""
    lat = south_deg + step_deg * np.arange(rows)
    lon = west_deg + step_deg * np.arange(cols)
    values = undulation(lat[:, None], lon[None, :]) * np.ones((rows, cols))
    as_float32 = values.astype(">f4")
    if not np.array_equal(as_float32.astype(np.float64), values):
        raise ValueError("grid values must be exactly representable in float32")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        handle.write(struct.pack(">4d2i", south_deg, west_deg, step_deg, step_deg, rows, cols))
        handle.write(as_float32.tobytes())
    return path


def linear_undulation(lat_deg: np.ndarray, lon_deg: np.ndarray) -> np.ndarray:
    """N = lat/4 - lon/8 + 3 (metres). Node values on whole degrees are exact in float32."""
    return lat_deg / 4.0 - lon_deg / 8.0 + 3.0


def australia_linear_grid(path: Path) -> Path:
    """A 1-degree grid over 45 S to 9 S, 108 E to 156 E with N = linear_undulation."""
    return write_gtx(path, -45.0, 108.0, 1.0, 37, 49, linear_undulation)
