"""Parametric antenna patterns (design doc section 5.3, parametric row).

Implemented: isotropic and the ideal half-wave dipole. ITU-R F.1336 and
F.699 need the Recommendation's text and are not implemented yet; asking for
one is an error, not a stand-in pattern.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt
from scipy.special import sici

from link_lyrebird.antenna.pattern import (
    FloatArray,
    GainQuantity,
    PatternFlag,
    PatternInfo,
    Provenance,
    info_flags,
)

_EULER_GAMMA = 0.57721566490153286060651209008240243


def _cin(x: float) -> float:
    """Cin(x) = integral from 0 to x of (1 - cos t) / t dt = gamma + ln x - Ci(x)."""
    _, ci = sici(x)
    return _EULER_GAMMA + math.log(x) - float(ci)


@dataclass(frozen=True)
class Isotropic:
    """0 dBi in every direction."""

    info: PatternInfo = field(
        default_factory=lambda: PatternInfo(
            name="parametric: isotropic",
            quantity=GainQuantity.DIRECTIVITY,
            provenance=Provenance.PARAMETRIC,
            frequency_hz=None,
            band=None,
        )
    )

    def gain_dbi(self, theta_rad: npt.ArrayLike, phi_rad: npt.ArrayLike) -> FloatArray:
        theta, phi = np.broadcast_arrays(
            np.asarray(theta_rad, dtype=np.float64), np.asarray(phi_rad, dtype=np.float64)
        )
        result: FloatArray = np.where(np.isnan(theta) | np.isnan(phi), np.nan, 0.0)
        return result

    def flags(self, frequency_hz: float) -> frozenset[PatternFlag]:
        return info_flags(self.info, frequency_hz)


# Peak directivity of a thin, lossless half-wave dipole with a sinusoidal
# current distribution. Its radiation intensity is proportional to
#   U(theta) = [cos((pi / 2) cos theta) / sin theta]^2,  U_max = 1 at theta = 90 deg,
# and the radiated power is P = 2 pi * integral_0^pi U sin(theta) dtheta
#   = 2 pi * Cin(2 pi) / 2 = pi Cin(2 pi).
# So D0 = 4 pi U_max / P = 4 / Cin(2 pi) = 1.6409... (2.1506 dBi).
HALF_WAVE_DIPOLE_PEAK_DIRECTIVITY = 4.0 / _cin(2.0 * math.pi)


@dataclass(frozen=True)
class HalfWaveDipole:
    """Ideal, lossless half-wave dipole along the antenna's z axis.

    D(theta) = D0 [cos((pi / 2) cos theta) / sin theta]^2, with D0 as above.
    The pattern scales with frequency (the dipole is a half wavelength at the
    link frequency), so it has no frequency tag. At theta = 0 and pi the
    directivity is zero, so the gain is -inf dBi; the link budget treats that
    as a real null, not a missing value.
    """

    info: PatternInfo = field(
        default_factory=lambda: PatternInfo(
            name="parametric: half_wave_dipole",
            quantity=GainQuantity.DIRECTIVITY,
            provenance=Provenance.PARAMETRIC,
            frequency_hz=None,
            band=None,
        )
    )

    def gain_dbi(self, theta_rad: npt.ArrayLike, phi_rad: npt.ArrayLike) -> FloatArray:
        theta, phi = np.broadcast_arrays(
            np.asarray(theta_rad, dtype=np.float64), np.asarray(phi_rad, dtype=np.float64)
        )
        sin_t = np.sin(theta)
        with np.errstate(divide="ignore", invalid="ignore"):
            shape = np.cos(0.5 * math.pi * np.cos(theta)) / sin_t
            gain = 10.0 * np.log10(HALF_WAVE_DIPOLE_PEAK_DIRECTIVITY * shape * shape)
        # sin(theta) is not exactly zero at theta = pi in floating point, so the
        # poles are set explicitly: the field is zero along the dipole axis.
        pole = np.abs(sin_t) < 1e-12
        result: FloatArray = np.where(pole, -np.inf, gain)
        result = np.where(np.isnan(theta) | np.isnan(phi), np.nan, result)
        return result

    def flags(self, frequency_hz: float) -> frozenset[PatternFlag]:
        return info_flags(self.info, frequency_hz)
