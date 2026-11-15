"""Geodesics on the WGS 84 ellipsoid (design doc section 4.1).

Ground distance, azimuths and points along a path follow the ellipsoid
geodesic, computed by PROJ's implementation of Karney's algorithm
(C. F. F. Karney, "Algorithms for geodesics", J. Geodesy 87(1), 43-55, 2013).
Projected coordinates are never used for distances.

Angles are radians at this interface and degrees only inside the PROJ call.
Azimuths are clockwise from true north. ``azimuth2_rad`` is the forward
azimuth at the second point: the direction of travel there, continuing along
the geodesic (not the back azimuth toward the first point).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from pyproj import Geod

from link_lyrebird.geometry.ellipsoid import WGS84, Ellipsoid

FloatArray = npt.NDArray[np.float64]


def _geod(ellipsoid: Ellipsoid) -> Geod:
    return Geod(a=ellipsoid.a_m, f=ellipsoid.f)


def _wrap_pi(angle_rad: FloatArray) -> FloatArray:
    """Wrap to (-pi, pi]."""
    wrapped = np.mod(angle_rad + np.pi, 2.0 * np.pi) - np.pi
    return np.where(wrapped <= -np.pi, wrapped + 2.0 * np.pi, wrapped)


@dataclass(frozen=True)
class GeodesicInverse:
    """Result of the inverse problem between two points."""

    distance_m: FloatArray
    azimuth1_rad: FloatArray
    """Forward azimuth at the first point, (-pi, pi]."""
    azimuth2_rad: FloatArray
    """Forward azimuth at the second point, (-pi, pi]."""


def geodesic_inverse(
    lat1_rad: npt.ArrayLike,
    lon1_rad: npt.ArrayLike,
    lat2_rad: npt.ArrayLike,
    lon2_rad: npt.ArrayLike,
    ellipsoid: Ellipsoid = WGS84,
) -> GeodesicInverse:
    """Shortest geodesic between two points: distance and forward azimuths."""
    arrays = np.broadcast_arrays(
        *(np.asarray(v, dtype=np.float64) for v in (lat1_rad, lon1_rad, lat2_rad, lon2_rad))
    )
    lat1, lon1, lat2, lon2 = (np.degrees(v).ravel() for v in arrays)
    az12, az21, dist = _geod(ellipsoid).inv(lon1, lat1, lon2, lat2)
    # PROJ returns the back azimuth at point 2 (toward point 1); the forward
    # azimuth there is that plus 180 degrees.
    shape = arrays[0].shape
    azimuth2 = _wrap_pi(np.radians(np.asarray(az21, dtype=np.float64)) + np.pi)
    return GeodesicInverse(
        distance_m=np.asarray(dist, dtype=np.float64).reshape(shape),
        azimuth1_rad=np.radians(np.asarray(az12, dtype=np.float64)).reshape(shape),
        azimuth2_rad=azimuth2.reshape(shape),
    )


def geodesic_direct(
    lat1_rad: npt.ArrayLike,
    lon1_rad: npt.ArrayLike,
    azimuth1_rad: npt.ArrayLike,
    distance_m: npt.ArrayLike,
    ellipsoid: Ellipsoid = WGS84,
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Point reached from (lat1, lon1) along azimuth1 after distance_m.

    Returns (lat2_rad, lon2_rad, azimuth2_rad), with azimuth2 the forward
    azimuth at the end point and lon2 in (-pi, pi].
    """
    arrays = np.broadcast_arrays(
        *(np.asarray(v, dtype=np.float64) for v in (lat1_rad, lon1_rad, azimuth1_rad, distance_m))
    )
    shape = arrays[0].shape
    lat1, lon1, az1 = (np.degrees(v).ravel() for v in arrays[:3])
    dist = arrays[3].ravel()
    lon2, lat2, az21 = _geod(ellipsoid).fwd(lon1, lat1, az1, dist)
    azimuth2 = _wrap_pi(np.radians(np.asarray(az21, dtype=np.float64)) + np.pi)
    return (
        np.radians(np.asarray(lat2, dtype=np.float64)).reshape(shape),
        _wrap_pi(np.radians(np.asarray(lon2, dtype=np.float64))).reshape(shape),
        azimuth2.reshape(shape),
    )


def geodesic_points(
    lat1_rad: float,
    lon1_rad: float,
    lat2_rad: float,
    lon2_rad: float,
    count: int,
    ellipsoid: Ellipsoid = WGS84,
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """``count`` equally spaced points along the geodesic, both ends included.

    Returns (lat_rad, lon_rad, distance_from_start_m), each of length ``count``.
    The end points are the inputs exactly.
    """
    if count < 2:
        raise ValueError(f"need at least 2 points along a geodesic, got {count}")
    inner = (
        _geod(ellipsoid).npts(
            np.degrees(lon1_rad),
            np.degrees(lat1_rad),
            np.degrees(lon2_rad),
            np.degrees(lat2_rad),
            count - 2,
        )
        if count > 2
        else []
    )
    lat = np.empty(count)
    lon = np.empty(count)
    lat[0], lon[0] = lat1_rad, lon1_rad
    lat[-1], lon[-1] = lat2_rad, lon2_rad
    if inner:
        inner_deg = np.asarray(inner, dtype=np.float64)
        lon[1:-1] = np.radians(inner_deg[:, 0])
        lat[1:-1] = np.radians(inner_deg[:, 1])
    total = geodesic_inverse(lat1_rad, lon1_rad, lat2_rad, lon2_rad, ellipsoid).distance_m
    distance = np.linspace(0.0, float(total), count)
    return lat, lon, distance
