"""Decibel helpers (design doc section 3; decision 0004).

Conventions:

- Power levels are dBm internally (``_dbm``); linear power is watts (``_w``).
  dBW appears only at the boundaries.
- Gains (``_dbi``) and losses or ratios (``_db``) are power ratios in dB.
- Powers are summed in linear watts, never by adding or averaging dB values.
- Missing values are NaN in arrays and propagate: any NaN input to a sum gives
  a NaN result. A NaN is never replaced by a number.

Each function accepts a Python float or a NumPy array. A float argument gives
a float result; an array argument gives a float64 array of the same shape.
"""

from __future__ import annotations

from typing import overload

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]

# 1 mW in watts: the reference power of dBm.
_MW_IN_W = 1e-3
# dBW to dBm offset: 10 log10(1 W / 1 mW) = 30 dB exactly.
_DBW_TO_DBM_DB = 30.0


def _check_non_negative(values: FloatArray, what: str) -> None:
    # NaN compares False, so missing values pass through untouched.
    if np.any(values < 0.0):
        raise ValueError(f"{what} must not be negative (a negative linear value has no dB form)")


@overload
def db_to_ratio(value_db: float) -> float: ...
@overload
def db_to_ratio(value_db: FloatArray) -> FloatArray: ...
def db_to_ratio(value_db: float | FloatArray) -> float | FloatArray:
    """Convert a power ratio in dB to a linear ratio: r = 10^(x / 10)."""
    result = np.power(10.0, np.asarray(value_db, dtype=np.float64) / 10.0)
    return float(result) if np.ndim(result) == 0 else result


@overload
def ratio_to_db(ratio: float) -> float: ...
@overload
def ratio_to_db(ratio: FloatArray) -> FloatArray: ...
def ratio_to_db(ratio: float | FloatArray) -> float | FloatArray:
    """Convert a linear power ratio to dB: x = 10 log10(r).

    A ratio of zero gives -inf dB. A negative ratio raises :class:`ValueError`.
    """
    values = np.asarray(ratio, dtype=np.float64)
    _check_non_negative(values, "a power ratio")
    with np.errstate(divide="ignore"):
        result = 10.0 * np.log10(values)
    return float(result) if np.ndim(result) == 0 else result


@overload
def dbm_to_w(power_dbm: float) -> float: ...
@overload
def dbm_to_w(power_dbm: FloatArray) -> FloatArray: ...
def dbm_to_w(power_dbm: float | FloatArray) -> float | FloatArray:
    """Convert a power level in dBm to watts: P_W = 1e-3 W x 10^(P_dBm / 10)."""
    result = _MW_IN_W * np.power(10.0, np.asarray(power_dbm, dtype=np.float64) / 10.0)
    return float(result) if np.ndim(result) == 0 else result


@overload
def w_to_dbm(power_w: float) -> float: ...
@overload
def w_to_dbm(power_w: FloatArray) -> FloatArray: ...
def w_to_dbm(power_w: float | FloatArray) -> float | FloatArray:
    """Convert watts to a power level in dBm: P_dBm = 10 log10(P_W / 1e-3 W).

    Zero watts gives -inf dBm. A negative power raises :class:`ValueError`.
    """
    values = np.asarray(power_w, dtype=np.float64)
    _check_non_negative(values, "a power in watts")
    with np.errstate(divide="ignore"):
        result = 10.0 * np.log10(values / _MW_IN_W)
    return float(result) if np.ndim(result) == 0 else result


@overload
def dbw_to_dbm(power_dbw: float) -> float: ...
@overload
def dbw_to_dbm(power_dbw: FloatArray) -> FloatArray: ...
def dbw_to_dbm(power_dbw: float | FloatArray) -> float | FloatArray:
    """Convert a boundary power level in dBW to dBm (add 30 dB)."""
    result = np.asarray(power_dbw, dtype=np.float64) + _DBW_TO_DBM_DB
    return float(result) if np.ndim(result) == 0 else result


@overload
def dbm_to_dbw(power_dbm: float) -> float: ...
@overload
def dbm_to_dbw(power_dbm: FloatArray) -> FloatArray: ...
def dbm_to_dbw(power_dbm: float | FloatArray) -> float | FloatArray:
    """Convert a power level in dBm to dBw for a boundary (subtract 30 dB)."""
    result = np.asarray(power_dbm, dtype=np.float64) - _DBW_TO_DBM_DB
    return float(result) if np.ndim(result) == 0 else result


def sum_powers_dbm(powers_dbm: npt.ArrayLike, axis: int | None = None) -> float | FloatArray:
    """Sum power levels in the linear domain and return the total in dBm.

    The levels are converted to watts, added, and converted back:
    P = 10 log10(sum_i 10^(P_i / 10)) dBm. Summing two equal powers gives
    +10 log10(2) dB (about 3.0103 dB) above either one.

    ``axis`` selects the axis to sum over (``None`` sums everything). If any
    summed level is NaN (missing), the result for that sum is NaN. An empty
    sum is an error, because no power is not the same as zero power.
    """
    values = np.asarray(powers_dbm, dtype=np.float64)
    if values.size == 0 or (axis is not None and values.shape[axis] == 0):
        raise ValueError("cannot sum an empty set of powers")
    total_w = np.sum(dbm_to_w(values), axis=axis)
    return w_to_dbm(total_w)
