"""Line of sight and Fresnel clearance over a profile (design doc 7.3).

The tool's own line-of-sight test works in the usual "curved profile" frame:
each profile height is raised by the Earth's bulge d_i (d - d_i) / (2 a_e)
for an effective Earth radius a_e = k R1 (k from the scenario, 4/3 by
default; R1 the WGS 84 mean radius, decision 0019), and the ray is the
straight line between the two antenna heights at the profile's ends.

- Clearance at a point is the ray height minus the curved terrain height,
  metres; positive when the ray passes above the point.
- The first Fresnel radius is F1 = sqrt(lambda d1 d2 / (d1 + d2))
  (design doc 7.3; ITU-R P.526-16 eq. 2 with n = 1).
- The clearance fraction at a point is clearance / F1. The worst obstacle is
  the intermediate point with the smallest fraction. The path is line of
  sight if every intermediate clearance is positive, and is reported as
  obstructed for diffraction purposes if the worst fraction is below 0.6.

Heights are in one reference throughout (the profile's ellipsoidal heights
and the antennas' ellipsoidal heights); distances are geodesic distances
along the profile. Only intermediate points are tested: the end points are
the ground under the antennas.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from link_lyrebird.geometry.ellipsoid import WGS84

FloatArray = npt.NDArray[np.float64]

SPEED_OF_LIGHT_M_S = 299_792_458.0
OBSTRUCTED_FRACTION = 0.6
"""Clearance below 0.6 F1 is reported as obstructed (design doc 7.3)."""


def effective_radius_m(k_factor: float) -> float:
    """a_e = k R1, metres (design doc 7.3; decision 0019)."""
    if not k_factor > 0:
        raise ValueError(f"k-factor must be positive, got {k_factor}")
    return k_factor * WGS84.mean_radius_m


def wavelength_m(frequency_hz: float) -> float:
    return SPEED_OF_LIGHT_M_S / frequency_hz


def first_fresnel_radius_m(
    frequency_hz: float, d1_m: npt.ArrayLike, d2_m: npt.ArrayLike
) -> FloatArray:
    """F1 = sqrt(lambda d1 d2 / (d1 + d2)), metres (P.526-16 eq. 2, n = 1)."""
    d1 = np.asarray(d1_m, dtype=np.float64)
    d2 = np.asarray(d2_m, dtype=np.float64)
    return np.sqrt(wavelength_m(frequency_hz) * d1 * d2 / (d1 + d2))


def earth_bulge_m(distance_m: FloatArray, length_m: float, effective_radius: float) -> FloatArray:
    """The Earth's bulge d_i (d - d_i) / (2 a_e) along a path of length d, metres."""
    return distance_m * (length_m - distance_m) / (2.0 * effective_radius)


def ray_height_m(
    distance_m: FloatArray, length_m: float, tx_height_m: float, rx_height_m: float
) -> FloatArray:
    """Height of the straight line between the antennas in the curved-profile frame."""
    return tx_height_m + (rx_height_m - tx_height_m) * distance_m / length_m


def radio_horizon_m(antenna_height_m: float, effective_radius: float) -> float:
    """Distance at which a ray from height h grazes smooth ground: sqrt(2 a_e h), metres.

    In the curved-profile frame the ground is y = x (d - x) / (2 a_e) and a ray
    from (0, h) to (d, 0) clears it everywhere iff h / d > d / (2 a_e).
    """
    return math.sqrt(2.0 * effective_radius * antenna_height_m)


@dataclass(frozen=True)
class Clearance:
    """Clearance of a path; see the module docstring."""

    line_of_sight: bool
    worst_fraction: float
    """Smallest clearance / F1 over the intermediate points (NaN with no intermediate point)."""
    worst_distance_m: float
    """Distance of the worst obstacle from the transmit end."""
    worst_clearance_m: float
    worst_fresnel_radius_m: float
    """F1 at the worst obstacle."""

    @property
    def obstructed(self) -> bool:
        """Clearance below 0.6 F1 at the worst obstacle (design doc 7.3)."""
        return self.worst_fraction < OBSTRUCTED_FRACTION


def clearance(
    distance_m: FloatArray,
    height_m: FloatArray,
    tx_height_m: float,
    rx_height_m: float,
    frequency_hz: float,
    effective_radius: float,
) -> Clearance:
    """Clearance of the ray between the antennas over a raw profile.

    ``distance_m`` and ``height_m`` are the profile (raw, no curvature);
    ``tx_height_m`` and ``rx_height_m`` are the antenna heights in the same
    reference, at distance 0 and at the last distance. The profile must be
    complete (no NaN); the caller checks.
    """
    d = float(distance_m[-1])
    x = distance_m[1:-1]
    if x.size == 0 or not d > 0:
        return Clearance(True, math.nan, math.nan, math.nan, math.nan)
    bulge = earth_bulge_m(x, d, effective_radius)
    ray = ray_height_m(x, d, tx_height_m, rx_height_m)
    clear = ray - (height_m[1:-1] + bulge)
    f1 = first_fresnel_radius_m(frequency_hz, x, d - x)
    fraction = clear / f1
    worst = int(np.argmin(fraction))
    return Clearance(
        line_of_sight=bool(np.all(clear > 0.0)),
        worst_fraction=float(fraction[worst]),
        worst_distance_m=float(x[worst]),
        worst_clearance_m=float(clear[worst]),
        worst_fresnel_radius_m=float(f1[worst]),
    )
