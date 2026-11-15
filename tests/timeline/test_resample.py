"""Resampling (Stage 4; design doc section 3.3).

Oracles: analytic motion from the synthetic log generator, and the closed
forms of linear interpolation and of rotation about a fixed axis.
"""

import math

import numpy as np
import pytest
from scipy.spatial.transform import Rotation
from synthetic.logs import circular_orbit, straight_line

from link_lyrebird.timeline.grid import timeline
from link_lyrebird.timeline.resample import resample_attitudes, resample_positions


@pytest.mark.construct
@pytest.mark.req("CONV-3.3-01")
def test_circular_orbit_resampled_to_10_hz_matches_the_chord_bound(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # A circle of radius R flown at speed v, sampled at 100 Hz (dt = 0.01 s),
    # resampled to 10 Hz. The output times are offset by half a sample so every
    # output falls midway between two samples, where linear interpolation's
    # error is largest: the sagitta of the chord, s = R (1 - cos(w dt / 2)),
    # w = v / R, pointing toward the centre. With R = 500 m, v = 100 m/s:
    # w dt / 2 = 1e-3 rad and s = 500 (1 - cos 1e-3) = 2.4999998e-4 m.
    radius, speed, dt = 500.0, 100.0, 0.01
    motion = circular_orbit(-30.0, 140.0, 1500.0, radius, speed)
    samples = np.arange(0, 6001) * dt  # 60 s at 100 Hz
    targets = timeline(0.0, 59.9, 0.1) + dt / 2
    out = resample_positions(samples, motion.position(samples), targets, max_gap_s=0.05)
    truth = motion.position(targets)
    error = np.linalg.norm(out - truth, axis=1)
    sagitta = radius * (1.0 - math.cos(speed / radius * dt / 2))
    with capsys.disabled():
        print(
            f"\n  orbit resampling: sagitta {sagitta:.6e} m, "
            f"error {error.min():.6e}..{error.max():.6e} m"
        )
    # The bound holds, and is reached (it is linear interpolation in ECEF, not a
    # better or worse method). ECEF rounding is ~1e-9 m, hence 1e-8 m.
    assert np.all(error <= sagitta + 1e-8)
    assert np.all(error >= sagitta - 1e-8)
    # The error points inward: every interpolated point is inside the circle by
    # the sagitta. The centre is the midpoint of two opposite points.
    half_turn = math.pi * radius / speed
    opposite = motion.position(np.array([0.0, half_turn]))
    centre = opposite.mean(axis=0)
    np.testing.assert_allclose(np.linalg.norm(out - centre, axis=1), radius - sagitta, atol=1e-8)


@pytest.mark.construct
@pytest.mark.req("CONV-3.3-01")
def test_straight_line_is_reproduced_exactly() -> None:
    motion = straight_line(10.0, 20.0, 500.0, (80.0, -30.0, 2.0))
    samples = np.arange(0, 101) * 0.1
    targets = np.linspace(0.0, 10.0, 357)
    out = resample_positions(samples, motion.position(samples), targets, max_gap_s=1.0)
    # Linear interpolation of linear motion is exact up to rounding (~1e-9 m).
    np.testing.assert_allclose(out, motion.position(targets), atol=1e-8)


def _axis_angle_quaternion(axis: np.ndarray, angle: float) -> np.ndarray:
    axis = axis / np.linalg.norm(axis)
    return np.concatenate([axis * math.sin(angle / 2), [math.cos(angle / 2)]])


def _hamilton(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    px, py, pz, pw = p
    qx, qy, qz, qw = q
    return np.array(
        [
            pw * qx + px * qw + py * qz - pz * qy,
            pw * qy - px * qz + py * qw + pz * qx,
            pw * qz + px * qy - py * qx + pz * qw,
            pw * qw - px * qx - py * qy - pz * qz,
        ]
    )


def _canonical(q: np.ndarray) -> np.ndarray:
    return q if q[3] >= 0 else -q


@pytest.mark.construct
@pytest.mark.req("CONV-3.3-02")
def test_slerp_midpoint_is_the_half_rotation() -> None:
    # Identity to yaw 90 degrees: the midpoint is yaw 45 degrees,
    # q = (0, 0, sin 22.5, cos 22.5).
    q0 = np.array([0.0, 0.0, 0.0, 1.0])
    q1 = _axis_angle_quaternion(np.array([0.0, 0.0, 1.0]), math.pi / 2)
    mid = resample_attitudes([0.0, 2.0], [q0, q1], [1.0], max_gap_s=5.0)[0]
    expected = np.array([0.0, 0.0, math.sin(math.pi / 8), math.cos(math.pi / 8)])
    np.testing.assert_allclose(mid, expected, atol=1e-15)

    # A general start attitude A and a rotation by 130 degrees about an oblique
    # axis n: q1 = A * exp(130/2 n), so the midpoint is A * exp(65/2 n),
    # formed with the Hamilton product written out here.
    a = _canonical(np.array([0.3, -0.5, 0.2, 0.787]) / np.linalg.norm([0.3, -0.5, 0.2, 0.787]))
    n = np.array([1.0, 2.0, -0.5])
    q1 = _hamilton(a, _axis_angle_quaternion(n, math.radians(130)))
    expected = _canonical(_hamilton(a, _axis_angle_quaternion(n, math.radians(65))))
    mid = resample_attitudes([10.0, 10.5], [a, q1], [10.25], max_gap_s=1.0)[0]
    np.testing.assert_allclose(mid, expected, atol=1e-14)
    # Quaternions q and -q are one rotation: giving the end as -q1 changes nothing
    # (SLERP takes the shorter arc).
    mid_neg = resample_attitudes([10.0, 10.5], [a, -q1], [10.25], max_gap_s=1.0)[0]
    np.testing.assert_allclose(mid_neg, expected, atol=1e-14)


@pytest.mark.construct
@pytest.mark.req("CONV-3.3-02")
def test_slerp_is_constant_rate_about_a_fixed_axis() -> None:
    # A constant yaw rate is reproduced exactly between samples at any fraction;
    # interpolating yaw, pitch and roll would not do this for an oblique axis.
    n = np.array([0.2, -0.7, 0.4])
    rate = math.radians(25.0)  # per second
    samples = np.array([0.0, 1.0, 2.0])
    quats = [_axis_angle_quaternion(n, rate * t) for t in samples]
    targets = np.array([0.1, 0.37, 1.5, 1.99])
    out = resample_attitudes(samples, quats, targets, max_gap_s=2.0)
    for t, q in zip(targets, out, strict=True):
        np.testing.assert_allclose(q, _canonical(_axis_angle_quaternion(n, rate * t)), atol=1e-14)


@pytest.mark.unit
@pytest.mark.req("CONV-3.3-03")
@pytest.mark.req("CONV-3.3-04")
def test_gaps_and_no_extrapolation() -> None:
    # Samples at 0, 1, 2, then a 5 s gap, then 7, 8. Gap limit 1.5 s.
    samples = np.array([0.0, 1.0, 2.0, 7.0, 8.0])
    positions = np.stack([samples * 10.0, np.zeros(5), np.zeros(5)], axis=1)
    quats = Rotation.from_rotvec(np.outer(samples * 0.1, [0.0, 0.0, 1.0])).as_quat()
    targets = np.array([-0.5, 0.0, 0.5, 2.0, 2.5, 4.0, 6.99, 7.0, 7.5, 8.0, 8.5])
    out = resample_positions(samples, positions, targets, max_gap_s=1.5)
    att = resample_attitudes(samples, quats, targets, max_gap_s=1.5)
    valid = ~np.isnan(out[:, 0])
    # Before the first and after the last sample: no value (no extrapolation).
    # Inside the 5 s gap: no value for every step. On a sample: its value, even
    # at the edge of the gap. Between close samples: interpolated.
    expected_valid = [False, True, True, True, False, False, False, True, True, True, False]
    assert valid.tolist() == expected_valid
    assert (~np.isnan(att[:, 0])).tolist() == expected_valid
    np.testing.assert_allclose(out[valid, 0], targets[valid] * 10.0, atol=1e-12)
    # Missing values are NaN, never zero.
    assert np.all(np.isnan(out[~valid]))
    assert np.all(np.isnan(att[~valid]))


@pytest.mark.unit
@pytest.mark.req("CONV-3.3-03")
def test_missing_samples_open_a_gap() -> None:
    samples = np.array([0.0, 1.0, 2.0, 3.0])
    positions = np.array([[0.0, 0, 0], [np.nan, np.nan, np.nan], [20.0, 0, 0], [30.0, 0, 0]])
    out = resample_positions(samples, positions, [0.5, 1.0, 2.5], max_gap_s=1.5)
    # With the sample at 1 s missing, 0 s to 2 s is a 2 s gap (> 1.5 s).
    assert np.isnan(out[0]).all() and np.isnan(out[1]).all()
    np.testing.assert_allclose(out[2], [25.0, 0.0, 0.0])
    # The same with the limit raised to 2 s: interpolated across.
    out = resample_positions(samples, positions, [0.5], max_gap_s=2.0)
    np.testing.assert_allclose(out[0], [5.0, 0.0, 0.0])


@pytest.mark.unit
def test_single_sample_and_no_sample() -> None:
    out = resample_positions([5.0], [[1.0, 2.0, 3.0]], [4.0, 5.0, 6.0], max_gap_s=1.0)
    assert np.isnan(out[0]).all() and np.isnan(out[2]).all()
    np.testing.assert_allclose(out[1], [1.0, 2.0, 3.0])
    att = resample_attitudes([5.0], [[0.0, 0.0, -1.0, 0.0]], [5.0], max_gap_s=1.0)
    np.testing.assert_allclose(att[0], [0.0, 0.0, 1.0, 0.0])  # w >= 0 form
    empty = resample_positions([0.0], [[np.nan, np.nan, np.nan]], [0.0], max_gap_s=1.0)
    assert np.isnan(empty).all()
    assert np.isnan(resample_attitudes([0.0], [[np.nan] * 4], [0.0], max_gap_s=1.0)).all()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("times", "gap", "message"),
    [
        ([0.0, 0.0], 1.0, "strictly increasing"),
        ([1.0, 0.0], 1.0, "strictly increasing"),
        ([0.0, np.nan], 1.0, "must not be missing"),
        ([0.0, 1.0], 0.0, "must be positive"),
        ([[0.0, 1.0]], 1.0, "one-dimensional"),
    ],
)
def test_invalid_inputs(times: list[float], gap: float, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        resample_positions(times, np.zeros((2, 3)), [0.5], max_gap_s=gap)
