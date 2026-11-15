"""Free-space basic transmission loss, ITU-R P.525-5 (11/2024).

Recommendation ITU-R P.525-5, Annex, section 2.3, equation (5):

    L_bf = 20 log10(4 pi d / lambda)  dB,  d and lambda in the same unit,

with lambda = c / f. (Equation (6), 32.4 + 20 log10 f + 20 log10 d, is the
same with the constant rounded; the exact form is used.) The Recommendation
states no validity limits: free space is a far-field reference at any
frequency. A distance of zero, or a missing one, has no loss: the result is
NaN, never -inf.

Free space is computed at the fast rate (decision 0011), so it is not a slow
model; as a plugin it is the primary model with no slow term.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import numpy.typing as npt

from link_lyrebird.propagation.model import Envelope, ModelResult, Parameters, PathInputs

FloatArray = npt.NDArray[np.float64]

SPEED_OF_LIGHT_M_S = 299_792_458.0
"""Exact, by the SI definition of the metre."""

MODEL_ID = "itu_p525"
STANDARD = "ITU-R P.525-5 (11/2024), Annex section 2.3, equation (5)"
IMPLEMENTATION = "link-lyrebird, closed form 20 log10(4 pi d f / c)"


def free_space_loss_db(distance_m: npt.ArrayLike, frequency_hz: float) -> FloatArray:
    """Free-space basic transmission loss L_bf in dB (positive), P.525-5 eq. (5).

    ``distance_m`` in metres; lambda = c / f. NaN where the distance is not
    positive or is missing.
    """
    if not frequency_hz > 0.0:
        raise ValueError(f"frequency must be positive, got {frequency_hz} Hz")
    d = np.asarray(distance_m, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        loss = 20.0 * np.log10(4.0 * np.pi * d * frequency_hz / SPEED_OF_LIGHT_M_S)
    result: FloatArray = np.where(d > 0.0, loss, np.nan)
    return result


class P525:
    """ITU-R P.525-5 as a plugin (design doc 10.3: primary, baseline, all frequencies)."""

    id = MODEL_ID
    standard = STANDARD
    implementation = IMPLEMENTATION
    envelope = Envelope(source="ITU-R P.525-5 states no limits")
    needs_profile = False
    handles_curvature = False
    kind: Literal["primary", "additive"] = "primary"
    parameters = Parameters()
    height_reference: Literal["ellipsoidal", "msl"] = "ellipsoidal"
    allowed_primaries: frozenset[str] = frozenset()
    slow = False

    def evaluate(self, path: PathInputs) -> ModelResult:
        loss = float(free_space_loss_db(path.range_m, path.frequency_hz))
        return ModelResult(loss, {"free_space_loss_db": loss}, None, frozenset())
