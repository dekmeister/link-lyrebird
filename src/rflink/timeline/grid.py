"""Timelines and aggregation (design doc section 11).

A timeline is a set of times on the internal timeline (seconds from the
scenario epoch) at whole multiples of its step: t_k = k x step. Anchoring to
the epoch, rather than to the first sample, makes the fast and analysis
timelines of every link line up. Each time is formed as k x step, not by
repeated addition, so no rounding accumulates.

Aggregation reduces a fast-rate series onto the analysis timeline. Analysis
step k covers the fast samples with t in [T_k - step/2, T_k + step/2), a
half-open window centred on T_k, so every fast sample belongs to exactly one
analysis step (decision 0010). For each step the minimum, the linear mean
and the maximum are returned. Dropping samples (decimation) is never used,
because it aliases roll and pitch oscillations into the gain.

Missing is null: a step with no fast sample in its window, or with any
missing sample in it, has no aggregate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]


def timeline(start_s: float, end_s: float, step_s: float) -> FloatArray:
    """Times k x step_s for every whole k with start_s <= k x step_s <= end_s."""
    if not step_s > 0.0:
        raise ValueError(f"a timeline step must be positive, got {step_s} s")
    if not (math.isfinite(start_s) and math.isfinite(end_s)) or end_s < start_s:
        raise ValueError(f"a timeline needs finite start <= end, got {start_s} s to {end_s} s")
    first = math.ceil(start_s / step_s)
    last = math.floor(end_s / step_s)
    # Guard against k x step landing just outside the span through rounding.
    while first * step_s < start_s:
        first += 1
    while last * step_s > end_s:
        last -= 1
    k = np.arange(first, last + 1, dtype=np.float64)
    return k * step_s


def median_sample_interval_s(sample_t_s: npt.ArrayLike) -> float:
    """Median interval between consecutive samples, seconds (a log's typical rate)."""
    t = np.asarray(sample_t_s, dtype=np.float64)
    if t.size < 2:
        raise ValueError("a sample interval needs at least two samples")
    return float(np.median(np.diff(t)))


def cap_fast_step(requested_step_s: float, sample_intervals_s: list[float]) -> float:
    """The fast step: the requested one, but no finer than the slowest log's rate.

    Design doc section 11: the fast timeline is "set by the scenario and
    capped by the slowest useful log rate". Resampling finer than the slowest
    log only interpolates; it adds no information.
    """
    if not requested_step_s > 0.0:
        raise ValueError(f"the fast step must be positive, got {requested_step_s} s")
    if not sample_intervals_s:
        return requested_step_s
    return max(requested_step_s, max(sample_intervals_s))


class Mean(Enum):
    """How the mean of an aggregate is formed."""

    ARITHMETIC = "arithmetic"
    """For linear quantities (range in metres, angles)."""
    LINEAR_POWER = "linear power"
    """For dB quantities (gains, losses, power levels): mean of 10^(x/10), back to dB."""


@dataclass(frozen=True)
class Aggregate:
    """Minimum, mean and maximum of a fast series over each analysis step."""

    minimum: FloatArray
    mean: FloatArray
    maximum: FloatArray
    count: npt.NDArray[np.int64]
    """Fast samples in each step's window."""


def window_bounds(
    fast_t_s: npt.ArrayLike, analysis_t_s: npt.ArrayLike, analysis_step_s: float
) -> tuple[npt.NDArray[np.intp], npt.NDArray[np.intp]]:
    """Index range [lo, hi) of the fast samples in each analysis step's window.

    Step k covers [T_k - step/2, T_k + step/2) (decision 0010). The edges are
    (k - 1/2) step and (k + 1/2) step with k the step index, each formed by one
    multiplication, so the upper edge of step k and the lower edge of step
    k + 1 are the same float and every fast sample falls in exactly one window.
    """
    t = np.asarray(fast_t_s, dtype=np.float64)
    centres = np.asarray(analysis_t_s, dtype=np.float64)
    if t.ndim != 1:
        raise ValueError("fast times must be one-dimensional")
    if not analysis_step_s > 0.0:
        raise ValueError(f"the analysis step must be positive, got {analysis_step_s} s")
    if np.any(np.diff(t) <= 0.0):
        raise ValueError("fast times must be strictly increasing")
    k = np.rint(centres / analysis_step_s)
    if np.any(np.abs(k * analysis_step_s - centres) > 1e-9 * np.maximum(1.0, np.abs(centres))):
        raise ValueError("analysis times must be whole multiples of the analysis step")
    lo = np.searchsorted(t, (k - 0.5) * analysis_step_s, side="left")
    hi = np.searchsorted(t, (k + 0.5) * analysis_step_s, side="left")
    return lo, hi


def aggregate(
    fast_t_s: npt.ArrayLike,
    values: npt.ArrayLike,
    analysis_t_s: npt.ArrayLike,
    analysis_step_s: float,
    mean: Mean,
) -> Aggregate:
    """Reduce a fast series onto the analysis timeline (see the module docstring)."""
    t = np.asarray(fast_t_s, dtype=np.float64)
    x = np.asarray(values, dtype=np.float64)
    centres = np.asarray(analysis_t_s, dtype=np.float64)
    if t.shape != x.shape or t.ndim != 1:
        raise ValueError("fast times and values must be one-dimensional and the same length")
    lo, hi = window_bounds(t, centres, analysis_step_s)
    n = centres.size
    minimum = np.full(n, np.nan)
    mean_out = np.full(n, np.nan)
    maximum = np.full(n, np.nan)
    count = (hi - lo).astype(np.int64)
    for i in range(n):
        window = x[lo[i] : hi[i]]
        if window.size == 0 or np.any(np.isnan(window)):
            continue
        minimum[i] = window.min()
        maximum[i] = window.max()
        if mean is Mean.ARITHMETIC:
            mean_out[i] = math.fsum(window) / window.size
        else:
            linear = np.power(10.0, window / 10.0)
            mean_out[i] = 10.0 * math.log10(math.fsum(linear) / window.size)
    return Aggregate(minimum=minimum, mean=mean_out, maximum=maximum, count=count)
