"""Nominal polarisation and mismatch loss (design doc section 5.4).

v1 models nominal polarisation only: linear along a reference axis of the
antenna frame (``linear_x``, ``linear_y``, ``linear_z``), or right- or
left-hand circular (IEEE handedness: looking along the direction of
propagation, the field rotates clockwise for right-hand).

Each antenna's polarisation is expressed as the complex unit field vector it
would *transmit* toward the other antenna, in a common Cartesian frame (ECEF
here), using the time convention exp(+j omega t):

- linear: the reference axis, rotated into the common frame and projected
  onto the plane perpendicular to the direction of propagation k, then
  normalised;
- circular: with a, b orthonormal and a x b = k, RHCP is (a - j b) / sqrt(2)
  and LHCP is (a + j b) / sqrt(2). Check for RHCP: Re{(a - j b) e^{j w t}} =
  a cos wt + b sin wt turns from a toward b, which is counter-clockwise about
  k seen from behind, i.e. clockwise looking along k: right-hand (IEEE).

The transmitter's vector uses k = (rx - tx) / |rx - tx|; the receiver's uses
its own transmit direction, -k. The polarisation loss factor is then

    PLF = |e_tx . rho_rx|^2   (plain product, no conjugate),

where rho_rx is the receiver's transmit-mode vector. This is the design
doc's formula L_pol = -10 log10 |e_tx . e_rx*|^2 with e_rx = conj(rho_rx),
the polarisation of a wave travelling along +k that the receiver is matched
to. Consequences (checked by tests): co-polar linear 0 dB; RHCP to RHCP
0 dB; RHCP to LHCP and crossed linear have PLF 0 and are capped; circular to
linear is 3.01 dB.

The loss is capped at the cross-polar limit (design doc 5.4: "capped at a
configurable cross-polar discrimination per antenna"). With one limit per
antenna, the link's cap is the smaller of the two: the less pure antenna sets
how deep a null can be (decision 0012).
"""

from __future__ import annotations

from enum import Enum

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]
ComplexArray = npt.NDArray[np.complex128]

# Below this transverse length (of a unit vector) a linear reference axis is
# taken to lie along the line of sight, where its polarisation is undefined.
_UNDEFINED_TRANSVERSE = 1e-9


class Polarisation(Enum):
    """Nominal polarisation of an antenna (scenario key ``polarisation``)."""

    LINEAR_X = "linear_x"
    LINEAR_Y = "linear_y"
    LINEAR_Z = "linear_z"
    RHCP = "rhcp"
    LHCP = "lhcp"

    @property
    def is_linear(self) -> bool:
        return self in (Polarisation.LINEAR_X, Polarisation.LINEAR_Y, Polarisation.LINEAR_Z)

    @property
    def reference_axis(self) -> FloatArray:
        """Unit reference direction in the antenna frame (linear polarisations only)."""
        axes = {
            Polarisation.LINEAR_X: (1.0, 0.0, 0.0),
            Polarisation.LINEAR_Y: (0.0, 1.0, 0.0),
            Polarisation.LINEAR_Z: (0.0, 0.0, 1.0),
        }
        if self not in axes:
            raise ValueError(f"{self.value} has no reference axis")
        return np.array(axes[self], dtype=np.float64)


def _transverse_basis(k: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Orthonormal a, b perpendicular to unit vectors k (..., 3), with a x b = k."""
    # Start from the coordinate axis least aligned with k, so the cross
    # product is well conditioned.
    helper = np.zeros_like(k)
    idx = np.argmin(np.abs(k), axis=-1)
    np.put_along_axis(helper, idx[..., None], 1.0, axis=-1)
    a = np.cross(helper, k)
    a = a / np.linalg.norm(a, axis=-1, keepdims=True)
    b = np.cross(k, a)
    return a, b


def field_vector(
    polarisation: Polarisation,
    reference_axis_common: npt.ArrayLike | None,
    propagation_common: npt.ArrayLike,
) -> ComplexArray:
    """Complex unit transmit field vector (..., 3) in the common frame.

    ``reference_axis_common`` is the antenna's linear reference axis rotated
    into the common frame (ignored for circular polarisation);
    ``propagation_common`` is the unit direction this antenna would transmit
    along. A linear axis along the line of sight has no transverse part: the
    result is NaN there.
    """
    k = np.asarray(propagation_common, dtype=np.float64)
    if polarisation.is_linear:
        if reference_axis_common is None:
            raise ValueError("a linear polarisation needs its reference axis")
        p = np.broadcast_to(np.asarray(reference_axis_common, dtype=np.float64), k.shape)
        transverse = p - np.sum(p * k, axis=-1, keepdims=True) * k
        length = np.linalg.norm(transverse, axis=-1, keepdims=True)
        with np.errstate(invalid="ignore", divide="ignore"):
            unit = np.where(length > _UNDEFINED_TRANSVERSE, transverse / length, np.nan)
        return unit.astype(np.complex128)
    a, b = _transverse_basis(k)
    sign = -1.0 if polarisation is Polarisation.RHCP else 1.0
    result: ComplexArray = (a + sign * 1j * b) / np.sqrt(2.0)
    return result


def polarisation_loss_factor(e_tx: ComplexArray, rho_rx: ComplexArray) -> FloatArray:
    """PLF = |e_tx . rho_rx|^2, both transmit-mode unit vectors (..., 3); in [0, 1]."""
    product = np.sum(np.asarray(e_tx) * np.asarray(rho_rx), axis=-1)
    plf: FloatArray = np.minimum(np.abs(product) ** 2, 1.0)
    return plf


def mismatch_loss_db(
    tx: Polarisation,
    tx_axis_common: npt.ArrayLike | None,
    rx: Polarisation,
    rx_axis_common: npt.ArrayLike | None,
    tx_to_rx_unit: npt.ArrayLike,
    cross_polar_limit_db: float,
) -> FloatArray:
    """Polarisation mismatch loss in dB (positive), capped at the cross-polar limit.

    ``tx_axis_common`` and ``rx_axis_common`` are each antenna's linear
    reference axis in the common frame (None for circular);
    ``tx_to_rx_unit`` is the unit vector from the transmit to the receive
    antenna in the same frame. ``cross_polar_limit_db`` is the cap for this
    link: the smaller of the two antennas' limits. NaN where the geometry
    leaves a polarisation undefined.
    """
    if not cross_polar_limit_db > 0.0:
        raise ValueError(f"the cross-polar limit must be positive, got {cross_polar_limit_db} dB")
    k = np.asarray(tx_to_rx_unit, dtype=np.float64)
    e_tx = field_vector(tx, tx_axis_common, k)
    rho_rx = field_vector(rx, rx_axis_common, -k)
    plf = polarisation_loss_factor(e_tx, rho_rx)
    with np.errstate(divide="ignore"):
        loss = -10.0 * np.log10(plf)
    loss = np.where(np.isnan(plf), np.nan, np.minimum(loss, cross_polar_limit_db))
    # -0.0 from log10(1) is stored as 0.0 so the results are byte-stable.
    result: FloatArray = loss + 0.0
    return result
