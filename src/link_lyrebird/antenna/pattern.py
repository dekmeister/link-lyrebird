"""Antenna gain patterns on the sphere (design doc section 5.2).

A pattern gives absolute gain in dBi as a function of the pattern angles of
design doc section 5.1: theta is the polar angle from the antenna's +z axis,
in [0, pi], and phi is measured from +x toward +y, in [0, 2 pi). These are
the spherical coordinates of IEEE Std 149 (decision 0009).

Two kinds of pattern share one interface (:class:`GainPattern`):

- :class:`PatternGrid`: absolute gain on a regular theta-phi grid covering the
  whole sphere, looked up by bilinear interpolation of the dB values. Every
  pattern file format is converted to this grid at import (design doc 5).
- Parametric patterns (:mod:`link_lyrebird.antenna.parametric`), evaluated from
  their closed-form expressions.

Every pattern carries what the link budget and the run manifest need to know
about it: whether it is directivity, gain or realised gain (so efficiency and
mismatch losses are counted once), its frequency tag and declared band, its
provenance, and any approximation made in building it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]

# Grids with a step coarser than this raise PatternFlag.COARSE_GRID (design doc
# 5.2: "A grid coarser than a set limit raises a warning"). 5 degrees is the
# step at which PLAN.md Stage 5 checks interpolation against a closed form;
# decision 0012.
COARSE_GRID_LIMIT_RAD = math.radians(5.0)

# A pattern's value at theta = 0 or pi must not depend on phi (decision 0009).
# Values at a pole that differ by more than this are an import error; decision 0012.
POLE_TOLERANCE_DB = 0.01


class PatternError(ValueError):
    """A pattern is malformed or cannot be read; the message names the file or field."""


class GainQuantity(Enum):
    """What a pattern's values are (design doc 5.2)."""

    DIRECTIVITY = "directivity"
    """No losses: efficiency and mismatch must be counted elsewhere."""
    GAIN = "gain"
    """Includes radiation efficiency, not impedance mismatch."""
    REALISED_GAIN = "realised_gain"
    """Includes radiation efficiency and impedance mismatch."""


class Provenance(Enum):
    """Where a pattern came from (design doc 5.2)."""

    DATASHEET = "datasheet"
    MEASURED_ISOLATED = "measured_isolated"
    """Measured on the antenna alone, not installed."""
    INSTALLED = "installed"
    """Measured or simulated as installed on the platform."""
    PARAMETRIC = "parametric"
    """A closed-form pattern (design doc 5.3, parametric row)."""


class PatternFlag(Enum):
    """Warnings attached to a pattern lookup; they travel to the results."""

    OUT_OF_BAND = "pattern_out_of_band"
    """The link frequency is outside the pattern's declared band (design doc 5.2)."""
    COARSE_GRID = "pattern_coarse_grid"
    """The grid step exceeds COARSE_GRID_LIMIT_RAD (design doc 5.2)."""
    APPROXIMATION = "pattern_approximation"
    """The pattern was reconstructed, for example from two cuts (design doc 5.3)."""


@dataclass(frozen=True)
class Band:
    """A declared frequency band, inclusive at both ends, in hertz."""

    low_hz: float
    high_hz: float

    def __post_init__(self) -> None:
        if not (0.0 < self.low_hz <= self.high_hz) or not math.isfinite(self.high_hz):
            raise PatternError(
                f"a band needs 0 < low <= high, got {self.low_hz} Hz to {self.high_hz} Hz"
            )

    def contains(self, frequency_hz: float) -> bool:
        return self.low_hz <= frequency_hz <= self.high_hz


@dataclass(frozen=True)
class PatternInfo:
    """Metadata every pattern declares (design doc 5.2)."""

    name: str
    """Human-readable source: a file path or the parametric pattern's name."""
    quantity: GainQuantity
    provenance: Provenance
    frequency_hz: float | None
    """Frequency tag; None for a pattern valid at any frequency (isotropic, scaled dipole)."""
    band: Band | None
    """Declared band around the frequency; None for a pattern valid at any frequency."""
    approximation: str | None = None
    """Named method used to build the pattern, if it is an approximation (design doc 5.3)."""
    sha256: str | None = None
    """SHA-256 of the pattern file, for the run manifest; None for parametric patterns."""

    def __post_init__(self) -> None:
        if (self.frequency_hz is None) != (self.band is None):
            raise PatternError(f"{self.name}: a frequency tag and a band go together")
        if (
            self.frequency_hz is not None
            and self.band is not None
            and not self.band.contains(self.frequency_hz)
        ):
            raise PatternError(
                f"{self.name}: frequency {self.frequency_hz} Hz is outside its declared band "
                f"{self.band.low_hz} Hz to {self.band.high_hz} Hz"
            )


class GainPattern(Protocol):
    """Absolute gain toward a direction in the antenna frame."""

    @property
    def info(self) -> PatternInfo: ...

    def gain_dbi(self, theta_rad: npt.ArrayLike, phi_rad: npt.ArrayLike) -> FloatArray:
        """Gain in dBi at pattern angles (radians); NaN where an angle is NaN."""
        ...

    def flags(self, frequency_hz: float) -> frozenset[PatternFlag]:
        """Warnings that apply to every lookup at this frequency."""
        ...


def info_flags(info: PatternInfo, frequency_hz: float) -> frozenset[PatternFlag]:
    """The flags that follow from a pattern's metadata at one frequency."""
    flags: set[PatternFlag] = set()
    if info.band is not None and not info.band.contains(frequency_hz):
        flags.add(PatternFlag.OUT_OF_BAND)
    if info.approximation is not None:
        flags.add(PatternFlag.APPROXIMATION)
    return frozenset(flags)


def _regular_axis(values: FloatArray, start: float, stop: float, what: str, name: str) -> float:
    """Check that an axis is regular from start to stop; return its step."""
    if values.ndim != 1 or values.size < 2:
        raise PatternError(f"{name}: the {what} axis needs at least two values")
    step = (stop - start) / (values.size - 1)
    expected = start + step * np.arange(values.size)
    # One part in 1e9 of a full turn: far below any angle a pattern file states.
    if not np.allclose(values, expected, rtol=0.0, atol=1e-9):
        raise PatternError(
            f"{name}: the {what} axis must be regular from {math.degrees(start):g} deg to "
            f"{math.degrees(stop):g} deg"
        )
    return step


@dataclass(frozen=True)
class PatternGrid:
    """Absolute gain on a regular theta-phi grid covering the whole sphere.

    - ``theta_rad``: (M,) from 0 to pi inclusive, regular.
    - ``phi_rad``: (N,) from 0 to 2 pi exclusive, regular; lookup wraps
      around from the last column to the first.
    - ``gain_dbi``: (M, N) finite values in dBi. Every row at a pole must be
      constant within POLE_TOLERANCE_DB (decision 0009).

    ``cross_polar`` is reserved for full complex patterns (separate theta and
    phi field components with phase), a later extension (design doc 5.4). It
    must be None in v1.
    """

    info: PatternInfo
    theta_rad: FloatArray
    phi_rad: FloatArray
    gain_dbi_grid: FloatArray
    cross_polar: None = None
    _theta_step: float = field(init=False, repr=False)
    _phi_step: float = field(init=False, repr=False)

    def __post_init__(self) -> None:
        name = self.info.name
        theta = np.asarray(self.theta_rad, dtype=np.float64)
        phi = np.asarray(self.phi_rad, dtype=np.float64)
        grid = np.asarray(self.gain_dbi_grid, dtype=np.float64)
        theta_step = _regular_axis(theta, 0.0, math.pi, "theta", name)
        if phi.ndim != 1 or phi.size < 2:
            raise PatternError(f"{name}: the phi axis needs at least two values")
        phi_step = 2.0 * math.pi / phi.size
        _regular_axis(phi, 0.0, 2.0 * math.pi - phi_step, "phi", name)
        if grid.shape != (theta.size, phi.size):
            raise PatternError(
                f"{name}: gain grid has shape {grid.shape}, expected {(theta.size, phi.size)}"
            )
        if not np.all(np.isfinite(grid)):
            raise PatternError(f"{name}: every gain value must be finite")
        for row, pole in ((0, "theta = 0 deg"), (-1, "theta = 180 deg")):
            spread = float(np.ptp(grid[row]))
            if spread > POLE_TOLERANCE_DB:
                raise PatternError(
                    f"{name}: the gain at {pole} varies with phi by {spread:.4g} dB; a pole has "
                    f"one value (allowed spread {POLE_TOLERANCE_DB} dB, decision 0009)"
                )
        object.__setattr__(self, "theta_rad", theta)
        object.__setattr__(self, "phi_rad", phi)
        object.__setattr__(self, "gain_dbi_grid", grid)
        object.__setattr__(self, "_theta_step", theta_step)
        object.__setattr__(self, "_phi_step", phi_step)

    @property
    def coarse(self) -> bool:
        """True if either grid step exceeds COARSE_GRID_LIMIT_RAD."""
        # A small allowance so a 5 degree grid written in degrees is not coarse.
        limit = COARSE_GRID_LIMIT_RAD * (1.0 + 1e-12)
        return self._theta_step > limit or self._phi_step > limit

    def gain_dbi(self, theta_rad: npt.ArrayLike, phi_rad: npt.ArrayLike) -> FloatArray:
        """Bilinear interpolation of the dB values over theta and phi (design doc 5.2).

        Phi wraps modulo 2 pi. Theta outside [0, pi] is an error; NaN angles
        give NaN.
        """
        theta = np.asarray(theta_rad, dtype=np.float64)
        phi = np.asarray(phi_rad, dtype=np.float64)
        theta, phi = np.broadcast_arrays(theta, phi)
        nan = np.isnan(theta) | np.isnan(phi)
        valid_theta = theta[~nan]
        if np.any((valid_theta < 0.0) | (valid_theta > math.pi)):
            raise PatternError(f"{self.info.name}: theta must be within [0, pi] rad")
        t = np.where(nan, 0.0, theta) / self._theta_step
        p = np.mod(np.where(nan, 0.0, phi), 2.0 * math.pi) / self._phi_step
        m = self.theta_rad.size
        n = self.phi_rad.size
        i0 = np.clip(np.floor(t).astype(np.int64), 0, m - 2)
        ft = t - i0
        j0 = np.floor(p).astype(np.int64) % n
        fp = p - np.floor(p)
        j1 = (j0 + 1) % n
        g = self.gain_dbi_grid
        value = (1.0 - ft) * ((1.0 - fp) * g[i0, j0] + fp * g[i0, j1]) + ft * (
            (1.0 - fp) * g[i0 + 1, j0] + fp * g[i0 + 1, j1]
        )
        result: FloatArray = np.where(nan, np.nan, value)
        return result

    def flags(self, frequency_hz: float) -> frozenset[PatternFlag]:
        flags = set(info_flags(self.info, frequency_hz))
        if self.coarse:
            flags.add(PatternFlag.COARSE_GRID)
        return frozenset(flags)


def sample_to_grid(
    pattern: GainPattern, info: PatternInfo, theta_step_rad: float, phi_step_rad: float
) -> PatternGrid:
    """Sample any pattern onto a regular grid (used to build grids and test fixtures)."""
    m = round(math.pi / theta_step_rad) + 1
    n = round(2.0 * math.pi / phi_step_rad)
    if not math.isclose((m - 1) * theta_step_rad, math.pi) or not math.isclose(
        n * phi_step_rad, 2.0 * math.pi
    ):
        raise PatternError("grid steps must divide 180 deg and 360 deg exactly")
    theta = np.linspace(0.0, math.pi, m)
    phi = 2.0 * math.pi * np.arange(n) / n
    tt, pp = np.meshgrid(theta, phi, indexing="ij")
    return PatternGrid(info, theta, phi, pattern.gain_dbi(tt, pp))
