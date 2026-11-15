"""Geometry: ellipsoid, frames, geodesics and datum handling."""

from rflink.geometry.datum import (
    DEFAULT_CRS,
    ELLIPSOIDAL,
    WGS84_ELLIPSOIDAL,
    DatumError,
    GeoidGrid,
    HorizontalTransform,
    PositionConverter,
    position_converter,
    resolve_horizontal,
)
from rflink.geometry.ellipsoid import WGS84, Ellipsoid
from rflink.geometry.frames import (
    ecef_to_geodetic,
    ecef_to_ned_matrix,
    ecef_vector_to_ned,
    geodetic_to_ecef,
    ned_vector_to_ecef,
    range_azimuth_elevation,
    wrap_two_pi,
)
from rflink.geometry.geodesic import (
    GeodesicInverse,
    geodesic_direct,
    geodesic_inverse,
    geodesic_points,
)

__all__ = [
    "DEFAULT_CRS",
    "ELLIPSOIDAL",
    "WGS84",
    "WGS84_ELLIPSOIDAL",
    "DatumError",
    "Ellipsoid",
    "GeodesicInverse",
    "GeoidGrid",
    "HorizontalTransform",
    "PositionConverter",
    "ecef_to_geodetic",
    "ecef_to_ned_matrix",
    "ecef_vector_to_ned",
    "geodesic_direct",
    "geodesic_inverse",
    "geodesic_points",
    "geodetic_to_ecef",
    "ned_vector_to_ecef",
    "position_converter",
    "range_azimuth_elevation",
    "resolve_horizontal",
    "wrap_two_pi",
]
