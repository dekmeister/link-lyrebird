"""Free-space basic transmission loss (ITU-R P.525; design doc sections 6 and 10).

The free-space basic transmission loss between isotropic antennas a distance
d apart, at wavelength lambda = c / f, is

    L_bf = 20 log10(4 pi d / lambda) dB.

This is the Friis free-space result: an isotropic antenna spreads power P
over a sphere of area 4 pi d^2, and an isotropic receiving antenna has
effective area lambda^2 / (4 pi), so the received fraction is
(lambda / (4 pi d))^2. ITU-R P.525 states this loss for point-to-point
links. The Recommendation's text was not available when this module was
written, so its version and equation number are not cited (decision 0013).
The expression above does not depend on the text: with f in MHz and d in km
it is the familiar 32.45 + 20 log10 f + 20 log10 d.

Free space is a far-field result with no validity limits of its own here.
The plugin framework (Stage 7) adds its envelope. A distance of zero, or a
missing one, has no loss: the result is NaN, never -inf.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]

SPEED_OF_LIGHT_M_S = 299_792_458.0
"""Exact, by the SI definition of the metre."""

MODEL_ID = "itu_p525"
STANDARD = "ITU-R P.525 (free-space basic transmission loss; version not confirmed, decision 0013)"
IMPLEMENTATION = "rflink, closed form 20 log10(4 pi d f / c)"


def free_space_loss_db(distance_m: npt.ArrayLike, frequency_hz: float) -> FloatArray:
    """Free-space basic transmission loss in dB (positive), for distances in metres.

    NaN where the distance is not positive or is missing.
    """
    if not frequency_hz > 0.0:
        raise ValueError(f"frequency must be positive, got {frequency_hz} Hz")
    d = np.asarray(distance_m, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        loss = 20.0 * np.log10(4.0 * np.pi * d * frequency_hz / SPEED_OF_LIGHT_M_S)
    result: FloatArray = np.where(d > 0.0, loss, np.nan)
    return result
