"""Antenna position and look direction (design doc sections 4.5 and 5.1).

The antenna phase centre in ECEF, from the platform reference point and the
lever arm in body axes:

    r_ant = r_ref + R_ned->ecef R_body->ned l_body

The unit vector toward the other antenna, in this antenna's frame:

    u_ant = R_body->ant R_ned->body R_ecef->ned (r_other - r_ant) / |r_other - r_ant|

Local NED is built at the platform's reference point, where the attitude is
defined (design doc 4.4: "rebuilt at each time step from the platform's
current position"). Pattern angles follow design doc 5.1: theta is the polar
angle from +z in [0, pi], phi is measured from +x toward +y in [0, 2 pi).
These are the spherical coordinates of IEEE Std 149 (antenna measurement
practice), the system antenna pattern files are normally given in
(decision 0009).
When theta is 0 or pi, phi has no meaning and is returned as 0; a pattern's
value at its poles must not depend on phi.

Fixed sites and ground vehicles use the same chain with a static or logged
attitude. All functions accept one time step or N (leading axis).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from link_lyrebird.geometry.attitude import Attitude, Mounting
from link_lyrebird.geometry.ellipsoid import WGS84, Ellipsoid
from link_lyrebird.geometry.frames import (
    ecef_to_geodetic,
    ecef_vector_to_ned,
    ned_vector_to_ecef,
    wrap_two_pi,
)

FloatArray = npt.NDArray[np.float64]


def antenna_position_ecef(
    reference_ecef_m: npt.ArrayLike,
    attitude: Attitude,
    lever_arm_body_m: npt.ArrayLike,
    ellipsoid: Ellipsoid = WGS84,
) -> FloatArray:
    """Antenna phase centre in ECEF, metres, shape (3,) or (N, 3).

    ``reference_ecef_m`` is the platform reference point (the point the log
    reports); ``lever_arm_body_m`` is the phase centre's offset from it in
    body axes (x forward, y right, z down).
    """
    reference = np.asarray(reference_ecef_m, dtype=np.float64)
    lat, lon, _ = ecef_to_geodetic(reference, ellipsoid)
    offset_ned = attitude.body_to_ned(np.asarray(lever_arm_body_m, dtype=np.float64))
    return reference + ned_vector_to_ecef(offset_ned, lat, lon)


@dataclass(frozen=True)
class LookAngles:
    """Direction to another antenna in this antenna's frame."""

    unit_antenna: FloatArray
    """Unit vector (..., 3) in the antenna frame."""
    theta_rad: FloatArray
    """Polar angle from the antenna's +z axis, [0, pi]."""
    phi_rad: FloatArray
    """Azimuth from +x toward +y, [0, 2 pi); 0 when theta is 0 or pi."""


def look_angles(
    antenna_ecef_m: npt.ArrayLike,
    target_ecef_m: npt.ArrayLike,
    reference_ecef_m: npt.ArrayLike,
    attitude: Attitude,
    mounting: Mounting,
    ellipsoid: Ellipsoid = WGS84,
) -> LookAngles:
    """Direction from an antenna to a target point, in the antenna's frame.

    ``reference_ecef_m`` is the antenna's platform reference point, which
    fixes the local NED frame the attitude is relative to. If the target
    coincides with the antenna there is no direction: the results are NaN.
    """
    antenna = np.asarray(antenna_ecef_m, dtype=np.float64)
    delta = np.asarray(target_ecef_m, dtype=np.float64) - antenna
    distance = np.linalg.norm(delta, axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        unit_ecef = np.where(distance > 0.0, delta / distance, np.nan)
    lat, lon, _ = ecef_to_geodetic(np.asarray(reference_ecef_m, dtype=np.float64), ellipsoid)
    unit_ned = ecef_vector_to_ned(unit_ecef, lat, lon)
    unit_body = attitude.ned_to_body(unit_ned)
    unit_ant = mounting.to_antenna(unit_body)
    x, y, z = unit_ant[..., 0], unit_ant[..., 1], unit_ant[..., 2]
    horizontal = np.hypot(x, y)
    theta = np.arctan2(horizontal, z)
    phi = np.where(horizontal > 0.0, wrap_two_pi(np.arctan2(y, x)), 0.0)
    phi = np.where(np.isnan(theta), np.nan, phi)
    return LookAngles(unit_antenna=unit_ant, theta_rad=theta, phi_rad=phi)


def antenna_vector_to_ecef(
    vector_antenna: npt.ArrayLike,
    reference_ecef_m: npt.ArrayLike,
    attitude: Attitude,
    mounting: Mounting,
    ellipsoid: Ellipsoid = WGS84,
) -> FloatArray:
    """Express a direction given in the antenna frame in ECEF axes, shape (3,) or (N, 3).

    The chain is the reverse of :func:`look_angles`:
    v_ecef = R_ned->ecef R_body->ned R_ant->body v_ant, with local NED at the
    platform reference point. Used to carry a linear polarisation's reference
    axis into the common frame (design doc 5.4).
    """
    lat, lon, _ = ecef_to_geodetic(np.asarray(reference_ecef_m, dtype=np.float64), ellipsoid)
    vector_body = mounting.to_body(np.asarray(vector_antenna, dtype=np.float64))
    return ned_vector_to_ecef(attitude.body_to_ned(vector_body), lat, lon)
