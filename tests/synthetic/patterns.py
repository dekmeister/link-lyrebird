"""Synthetic antenna patterns with answers known by construction (PLAN.md, Stage 5).

- :func:`lobe_gain_dbi`: a deliberately asymmetric pattern with a single lobe
  toward a chosen (theta, phi). Its gain depends only on the angle gamma
  between the look direction and the lobe direction:

      G(gamma) = PEAK_DBI - SPAN_DB * (1 - cos gamma) / 2

  so it is PEAK_DBI at the lobe, PEAK_DBI - SPAN_DB directly opposite, and
  strictly decreasing in between. It is not power-normalised; it exists only
  to show that an importer puts the lobe where it belongs.
- Writers for the two lyrebird pattern CSV formats, so tests can build files
  from any function of (theta, phi) without going through the importer.

Angles follow design doc 5.1: theta from +z, phi from +x toward +y.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]

PEAK_DBI = 10.0
SPAN_DB = 30.0


def unit_vector(theta_rad: npt.ArrayLike, phi_rad: npt.ArrayLike) -> FloatArray:
    """Antenna-frame unit vector for pattern angles (design doc 5.1)."""
    t = np.asarray(theta_rad, dtype=np.float64)
    p = np.asarray(phi_rad, dtype=np.float64)
    return np.stack([np.sin(t) * np.cos(p), np.sin(t) * np.sin(p), np.cos(t)], axis=-1)


def lobe_gain_dbi(
    theta_rad: npt.ArrayLike, phi_rad: npt.ArrayLike, lobe_theta_rad: float, lobe_phi_rad: float
) -> FloatArray:
    """The single-lobe pattern above, with its lobe toward (lobe_theta, lobe_phi)."""
    cos_gamma = np.sum(
        unit_vector(theta_rad, phi_rad) * unit_vector(lobe_theta_rad, lobe_phi_rad), axis=-1
    )
    result: FloatArray = PEAK_DBI - SPAN_DB * (1.0 - cos_gamma) / 2.0
    return result


def _header(kind: str, frequency: str, band: str, quantity: str, provenance: str) -> str:
    return (
        f"# lyrebird-pattern: {kind} 1\n"
        f"# frequency: {frequency}\n"
        f"# band: {band}\n"
        f"# quantity: {quantity}\n"
        f"# provenance: {provenance}\n"
    )


def write_grid_3d(
    path: Path,
    gain: Callable[[FloatArray, FloatArray], FloatArray],
    theta_step_deg: float = 5.0,
    phi_step_deg: float = 5.0,
    *,
    frequency: str = "1.35 GHz",
    band: str = "1.3 GHz to 1.4 GHz",
    quantity: str = "realised_gain",
    provenance: str = "datasheet",
    reverse_rows: bool = False,
) -> None:
    """Write a grid-3d pattern file sampling ``gain(theta_rad, phi_rad)``.

    Rows are written theta-major, or in reverse order with ``reverse_rows``
    (the format allows any order).
    """
    rows = []
    m = round(180.0 / theta_step_deg) + 1
    n = round(360.0 / phi_step_deg)
    for i in range(m):
        for j in range(n):
            theta_deg = i * theta_step_deg
            phi_deg = j * phi_step_deg
            value = float(gain(np.radians(np.array(theta_deg)), np.radians(np.array(phi_deg))))
            rows.append(f"{theta_deg:g},{phi_deg:g},{value!r}\n")
    if reverse_rows:
        rows.reverse()
    text = (
        _header("grid-3d", frequency, band, quantity, provenance) + "theta_deg,phi_deg,gain_dbi\n"
    )
    path.write_text(text + "".join(rows), encoding="utf-8")


def write_two_cut(
    path: Path,
    gain: Callable[[FloatArray, FloatArray], FloatArray],
    horizontal_step_deg: float = 5.0,
    vertical_step_deg: float = 5.0,
    *,
    frequency: str = "1.35 GHz",
    band: str = "1.3 GHz to 1.4 GHz",
    quantity: str = "gain",
    provenance: str = "datasheet",
) -> None:
    """Write a two-cut pattern file from ``gain`` on its principal planes.

    Horizontal: theta = 90 deg, angle = phi. Vertical: psi from +z toward +x,
    psi <= 180 deg is (theta = psi, phi = 0), psi > 180 deg is
    (theta = 360 deg - psi, phi = 180 deg). This mapping is written out here
    independently of the importer.
    """
    lines = [_header("two-cut", frequency, band, quantity, provenance), "cut,angle_deg,gain_dbi\n"]
    for j in range(round(360.0 / horizontal_step_deg)):
        phi_deg = j * horizontal_step_deg
        value = float(gain(np.radians(np.array(90.0)), np.radians(np.array(phi_deg))))
        lines.append(f"horizontal,{phi_deg:g},{value!r}\n")
    for k in range(round(360.0 / vertical_step_deg)):
        psi_deg = k * vertical_step_deg
        theta_deg, phi_deg = (psi_deg, 0.0) if psi_deg <= 180.0 else (360.0 - psi_deg, 180.0)
        value = float(gain(np.radians(np.array(theta_deg)), np.radians(np.array(phi_deg))))
        lines.append(f"vertical,{psi_deg:g},{value!r}\n")
    path.write_text("".join(lines), encoding="utf-8")


def lobe(theta_deg: float, phi_deg: float) -> Callable[[FloatArray, FloatArray], FloatArray]:
    """A gain function with its single lobe toward (theta_deg, phi_deg)."""
    t, p = math.radians(theta_deg), math.radians(phi_deg)
    return lambda theta, phi: lobe_gain_dbi(theta, phi, t, p)
