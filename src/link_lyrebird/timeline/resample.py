"""Resampling trajectories onto a timeline (design doc section 3.3).

- Position is interpolated linearly in ECEF between the two samples that
  bracket each target time.
- Attitude is interpolated by quaternion SLERP (constant angular rate along
  the shorter arc). Euler angles are never interpolated.
- No extrapolation: a target time before the first or after the last valid
  sample has no value.
- Gap limit: a target time inside an interval between samples longer than
  ``max_gap_s`` has no value. A target time exactly on a sample takes that
  sample's value whatever the neighbouring intervals.
- Missing is null: samples with a missing value (NaN) are left out before
  bracketing, so they open a gap; values that cannot be formed are NaN.

``max_gap_s`` has no default (PLAN.md open question: default gap limit).
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
from scipy.spatial.transform import Rotation

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.intp]


def _check_times(sample_t_s: FloatArray, max_gap_s: float) -> None:
    if not max_gap_s > 0.0:
        raise ValueError(f"max_gap_s must be positive, got {max_gap_s}")
    if sample_t_s.ndim != 1:
        raise ValueError("sample times must be one-dimensional")
    if np.any(np.isnan(sample_t_s)):
        raise ValueError("sample times must not be missing")
    if np.any(np.diff(sample_t_s) <= 0.0):
        raise ValueError("sample times must be strictly increasing")


def _brackets(
    sample_t_s: FloatArray, target_t_s: FloatArray, max_gap_s: float
) -> tuple[IntArray, FloatArray, BoolArray]:
    """Left sample index, fraction in [0, 1] and validity for each target time."""
    n = sample_t_s.size
    target = np.asarray(target_t_s, dtype=np.float64)
    valid = np.zeros(target.shape, dtype=bool)
    index = np.zeros(target.shape, dtype=np.intp)
    fraction = np.zeros(target.shape, dtype=np.float64)
    if n == 0:
        return index, fraction, valid
    exact = np.searchsorted(sample_t_s, target, side="left")
    on_sample = (exact < n) & (sample_t_s[np.minimum(exact, n - 1)] == target)
    if n >= 2:
        left = np.clip(np.searchsorted(sample_t_s, target, side="right") - 1, 0, n - 2)
        t0, t1 = sample_t_s[left], sample_t_s[left + 1]
        inside = (target >= sample_t_s[0]) & (target <= sample_t_s[-1])
        short = (t1 - t0) <= max_gap_s
        between = inside & short
        index = np.where(between, left, index)
        fraction = np.where(between, (target - t0) / (t1 - t0), fraction)
        valid = between
    # Exact hits: use the sample itself (left index, fraction 0, or the last
    # sample as the right end of the final interval).
    hit = on_sample & ~valid
    if np.any(hit):
        hit_index = exact[hit]
        if n >= 2:
            last = hit_index == n - 1
            index[hit] = np.where(last, n - 2, hit_index)
            fraction[hit] = np.where(last, 1.0, 0.0)
        else:
            index[hit] = 0
            fraction[hit] = 0.0
        valid = valid | hit
    return index, fraction, valid


def resample_positions(
    sample_t_s: npt.ArrayLike,
    ecef_m: npt.ArrayLike,
    target_t_s: npt.ArrayLike,
    max_gap_s: float,
) -> FloatArray:
    """Positions (M, 3) in ECEF at the target times; NaN rows where there is no value."""
    t = np.asarray(sample_t_s, dtype=np.float64)
    positions = np.asarray(ecef_m, dtype=np.float64)
    _check_times(t, max_gap_s)
    keep = ~np.any(np.isnan(positions), axis=-1)
    t, positions = t[keep], positions[keep]
    target = np.asarray(target_t_s, dtype=np.float64)
    index, fraction, valid = _brackets(t, target, max_gap_s)
    out = np.full((*target.shape, 3), np.nan)
    if not np.any(valid):
        return out
    if t.size == 1:
        out[valid] = positions[0]
        return out
    p0 = positions[index[valid]]
    p1 = positions[index[valid] + 1]
    f = fraction[valid][:, None]
    out[valid] = p0 + f * (p1 - p0)
    return out


def resample_attitudes(
    sample_t_s: npt.ArrayLike,
    quaternion_xyzw: npt.ArrayLike,
    target_t_s: npt.ArrayLike,
    max_gap_s: float,
) -> FloatArray:
    """Attitude quaternions (M, 4), x y z w with w >= 0, by SLERP; NaN rows where none.

    Between samples q0 and q1 the result is q0 * exp(f * log(q0^-1 q1)), the
    rotation at fraction f along the shorter arc from q0 to q1.
    """
    t = np.asarray(sample_t_s, dtype=np.float64)
    quats = np.asarray(quaternion_xyzw, dtype=np.float64)
    _check_times(t, max_gap_s)
    keep = ~np.any(np.isnan(quats), axis=-1)
    t, quats = t[keep], quats[keep]
    target = np.asarray(target_t_s, dtype=np.float64)
    index, fraction, valid = _brackets(t, target, max_gap_s)
    out = np.full((*target.shape, 4), np.nan)
    if not np.any(valid):
        return out
    if t.size == 1:
        out[valid] = Rotation.from_quat(quats[0]).as_quat(canonical=True)
        return out
    r0 = Rotation.from_quat(quats[index[valid]])
    r1 = Rotation.from_quat(quats[index[valid] + 1])
    step = (r0.inv() * r1).as_rotvec()
    partial = Rotation.from_rotvec(step * fraction[valid][:, None])
    out[valid] = (r0 * partial).as_quat(canonical=True)
    return out
