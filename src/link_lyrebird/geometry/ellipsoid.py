"""Reference ellipsoids (design doc section 4).

WGS 84 is the internal ellipsoid. Its defining parameters are the semi-major
axis a = 6378137 m and the inverse flattening 1/f = 298.257223563 (NIMA
TR8350.2, 3rd ed., Table 3.1). The test suite checks them against PROJ's
database. Other ellipsoids exist here only so that tests can use a sphere,
for which closed-form answers are exact.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Ellipsoid:
    """An oblate ellipsoid of revolution given by a and f.

    ``a_m`` is the semi-major axis in metres and ``f`` the flattening
    (dimensionless, 0 for a sphere).
    """

    name: str
    a_m: float
    f: float

    def __post_init__(self) -> None:
        if not self.a_m > 0.0:
            raise ValueError(f"semi-major axis must be positive, got {self.a_m} m")
        if not 0.0 <= self.f < 1.0:
            raise ValueError(f"flattening must be in [0, 1), got {self.f}")

    @property
    def b_m(self) -> float:
        """Semi-minor axis b = a (1 - f), metres."""
        return self.a_m * (1.0 - self.f)

    @property
    def e2(self) -> float:
        """First eccentricity squared e^2 = f (2 - f)."""
        return self.f * (2.0 - self.f)

    @property
    def ep2(self) -> float:
        """Second eccentricity squared e'^2 = e^2 / (1 - e^2)."""
        return self.e2 / (1.0 - self.e2)

    @property
    def mean_radius_m(self) -> float:
        """Mean radius R1 = (2a + b) / 3, metres.

        The "true radius" that the effective Earth radius k R1 is built on for
        line of sight, Fresnel clearance and diffraction (design doc 7.3;
        decision 0019). For WGS 84, R1 = 6 371 008.771 m.
        """
        return (2.0 * self.a_m + self.b_m) / 3.0

    def prime_vertical_radius_m(self, lat_rad: float) -> float:
        """Prime-vertical radius of curvature N = a / sqrt(1 - e^2 sin^2 lat), metres."""
        s = math.sin(lat_rad)
        return self.a_m / math.sqrt(1.0 - self.e2 * s * s)

    def meridian_radius_m(self, lat_rad: float) -> float:
        """Meridian radius of curvature M = a (1 - e^2) / (1 - e^2 sin^2 lat)^(3/2), metres."""
        s = math.sin(lat_rad)
        return self.a_m * (1.0 - self.e2) / math.pow(1.0 - self.e2 * s * s, 1.5)


WGS84 = Ellipsoid(name="WGS 84", a_m=6378137.0, f=1.0 / 298.257223563)
