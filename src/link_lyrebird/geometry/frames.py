"""Geodetic, ECEF and local NED frames (design doc section 4.1).

Conventions:

- ECEF: Earth-centred, Earth-fixed Cartesian, metres. +z along the rotation
  axis toward the north pole, +x through latitude 0, longitude 0.
- Geodetic: latitude and longitude in radians, height above the ellipsoid in
  metres. Latitude is the geodetic (normal) latitude.
- Local NED: north, east, down at a point; "down" is along the inward
  ellipsoid normal, so "up" is the direction of geodetic latitude.
- Azimuth is clockwise from true north, in radians, in [0, 2 pi). Elevation is
  positive above the local horizontal plane, in radians, in [-pi/2, pi/2].

All functions are vectorised: inputs broadcast, and the last axis of a vector
array holds (x, y, z) or (north, east, down).
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from link_lyrebird.geometry.ellipsoid import WGS84, Ellipsoid

FloatArray = npt.NDArray[np.float64]

# Fixed-point iterations of Bowring's latitude formula after his initial value.
# Measured over 2e6 random points from -1 km to 100 km, including the poles and
# the antimeridian, the round trip stops improving after 2 iterations (the
# residual is then float64 rounding, about 4e-9 m); 3 leaves a margin.
_BOWRING_ITERATIONS = 3


def geodetic_to_ecef(
    lat_rad: npt.ArrayLike,
    lon_rad: npt.ArrayLike,
    height_m: npt.ArrayLike,
    ellipsoid: Ellipsoid = WGS84,
) -> FloatArray:
    """Convert geodetic coordinates to ECEF, metres; returns shape (..., 3).

    x = (N + h) cos(lat) cos(lon); y = (N + h) cos(lat) sin(lon);
    z = (N (1 - e^2) + h) sin(lat), with N = a / sqrt(1 - e^2 sin^2(lat)).
    """
    lat = np.asarray(lat_rad, dtype=np.float64)
    lon = np.asarray(lon_rad, dtype=np.float64)
    h = np.asarray(height_m, dtype=np.float64)
    sin_lat = np.sin(lat)
    cos_lat = np.cos(lat)
    n = ellipsoid.a_m / np.sqrt(1.0 - ellipsoid.e2 * sin_lat * sin_lat)
    x = (n + h) * cos_lat * np.cos(lon)
    y = (n + h) * cos_lat * np.sin(lon)
    z = (n * (1.0 - ellipsoid.e2) + h) * sin_lat
    return np.stack(np.broadcast_arrays(x, y, z), axis=-1)


def ecef_to_geodetic(
    ecef_m: npt.ArrayLike, ellipsoid: Ellipsoid = WGS84
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Convert ECEF (..., 3) metres to (lat_rad, lon_rad, height_m).

    Latitude uses Bowring's formula (Survey Review 23(181), 1976) iterated on
    the parametric latitude u:
    tan(lat) = (z + e'^2 b sin^3 u) / (p - e^2 a cos^3 u), tan(u) = (1 - f) tan(lat),
    with p = sqrt(x^2 + y^2). Height uses
    h = p cos(lat) + z sin(lat) - a sqrt(1 - e^2 sin^2(lat)),
    which stays accurate at the poles where p cos(lat) and N vanish together.
    Longitude is atan2(y, x) in (-pi, pi]. Valid for points well away from the
    Earth's centre (the tool's range, -1 km to beyond 100 km, is far inside).
    """
    xyz = np.asarray(ecef_m, dtype=np.float64)
    x, y, z = xyz[..., 0], xyz[..., 1], xyz[..., 2]
    a, b, f = ellipsoid.a_m, ellipsoid.b_m, ellipsoid.f
    e2, ep2 = ellipsoid.e2, ellipsoid.ep2
    p = np.hypot(x, y)
    lon = np.arctan2(y, x)
    u = np.arctan2(z * a, p * b)
    lat = u
    for _ in range(_BOWRING_ITERATIONS):
        sin_u, cos_u = np.sin(u), np.cos(u)
        lat = np.arctan2(z + ep2 * b * sin_u**3, p - e2 * a * cos_u**3)
        u = np.arctan2((1.0 - f) * np.sin(lat), np.cos(lat))
    sin_lat = np.sin(lat)
    height = p * np.cos(lat) + z * sin_lat - a * np.sqrt(1.0 - e2 * sin_lat * sin_lat)
    return lat, lon, height


def ecef_to_ned_matrix(lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike) -> FloatArray:
    """Rotation matrix R_ecef->ned at a point; shape (..., 3, 3).

    Rows are the north, east and down unit vectors expressed in ECEF, so
    ``v_ned = R @ v_ecef``. The transpose maps NED back to ECEF.

    north = (-sin(lat) cos(lon), -sin(lat) sin(lon), cos(lat))
    east  = (-sin(lon), cos(lon), 0)
    down  = (-cos(lat) cos(lon), -cos(lat) sin(lon), -sin(lat))
    """
    lat = np.asarray(lat_rad, dtype=np.float64)
    lon = np.asarray(lon_rad, dtype=np.float64)
    lat, lon = np.broadcast_arrays(lat, lon)
    sl, cl = np.sin(lat), np.cos(lat)
    so, co = np.sin(lon), np.cos(lon)
    zero = np.zeros_like(lat)
    north = np.stack([-sl * co, -sl * so, cl], axis=-1)
    east = np.stack([-so, co, zero], axis=-1)
    down = np.stack([-cl * co, -cl * so, -sl], axis=-1)
    return np.stack([north, east, down], axis=-2)


def ecef_vector_to_ned(
    vector_ecef_m: npt.ArrayLike, lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike
) -> FloatArray:
    """Express ECEF vectors (..., 3) in the local NED frame at (lat, lon)."""
    rotation = ecef_to_ned_matrix(lat_rad, lon_rad)
    vectors = np.asarray(vector_ecef_m, dtype=np.float64)
    result: FloatArray = np.einsum("...ij,...j->...i", rotation, vectors)
    return result


def ned_vector_to_ecef(
    vector_ned: npt.ArrayLike, lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike
) -> FloatArray:
    """Express local NED vectors (..., 3) at (lat, lon) in ECEF."""
    rotation = ecef_to_ned_matrix(lat_rad, lon_rad)
    vectors = np.asarray(vector_ned, dtype=np.float64)
    result: FloatArray = np.einsum("...ji,...j->...i", rotation, vectors)
    return result


def wrap_two_pi(angle_rad: npt.ArrayLike) -> FloatArray:
    """Wrap angles to [0, 2 pi).

    ``np.mod`` of a tiny negative angle rounds to exactly 2 pi, which is
    outside the range; such results are mapped to 0.
    """
    wrapped = np.mod(np.asarray(angle_rad, dtype=np.float64), 2.0 * np.pi)
    return np.where(wrapped >= 2.0 * np.pi, 0.0, wrapped)


def range_azimuth_elevation(
    from_ecef_m: npt.ArrayLike,
    to_ecef_m: npt.ArrayLike,
    ellipsoid: Ellipsoid = WGS84,
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Straight-line range, azimuth and elevation from one point to another.

    Returns (range_m, azimuth_rad, elevation_rad). Range is the ECEF distance
    (design doc section 4.1). Azimuth (clockwise from true north, [0, 2 pi))
    and elevation (above the local horizontal) are measured in the local NED
    frame at the first point. When the points coincide, range is 0 and the
    angles are NaN: there is no direction.
    """
    origin = np.asarray(from_ecef_m, dtype=np.float64)
    target = np.asarray(to_ecef_m, dtype=np.float64)
    lat, lon, _ = ecef_to_geodetic(origin, ellipsoid)
    delta = target - origin
    ned = ecef_vector_to_ned(delta, lat, lon)
    north, east, down = ned[..., 0], ned[..., 1], ned[..., 2]
    range_m = np.linalg.norm(delta, axis=-1)
    horizontal = np.hypot(north, east)
    with np.errstate(invalid="ignore"):
        azimuth = wrap_two_pi(np.arctan2(east, north))
        elevation = np.arctan2(-down, horizontal)
    coincident = range_m == 0.0
    azimuth = np.where(coincident, np.nan, azimuth)
    elevation = np.where(coincident, np.nan, elevation)
    return range_m, azimuth, elevation
