"""Timelines and aggregation (Stage 4; design doc section 11).

Expected aggregates are computed here from the same sample values with
Python's ``min``, ``max`` and ``math.fsum``, independently of NumPy.
"""

import math

import numpy as np
import pytest

from link_lyrebird.geometry.antenna_frame import look_angles
from link_lyrebird.geometry.attitude import Attitude, Mounting
from link_lyrebird.geometry.frames import geodetic_to_ecef
from link_lyrebird.timeline.grid import (
    Mean,
    aggregate,
    cap_fast_step,
    median_sample_interval_s,
    timeline,
)


@pytest.mark.unit
@pytest.mark.req("CONV-11.2-02")
def test_timelines_are_whole_multiples_of_the_step() -> None:
    t = timeline(0.05, 1.0, 0.1)
    # k x 0.1 for k = 1 .. 10, each formed by one multiplication.
    assert t.tolist() == [k * 0.1 for k in range(1, 11)]
    assert timeline(-0.3, 0.3, 0.25).tolist() == [-0.25, 0.0, 0.25]
    assert timeline(2.0, 2.0, 1.0).tolist() == [2.0]
    assert timeline(2.1, 2.9, 1.0).size == 0
    for start, end, step in [(0.0, 1.0, 0.0), (1.0, 0.0, 1.0), (0.0, math.inf, 1.0)]:
        with pytest.raises(ValueError):
            timeline(start, end, step)


@pytest.mark.unit
@pytest.mark.req("CONV-11.2-02")
def test_fast_step_is_capped_by_the_slowest_log() -> None:
    assert median_sample_interval_s([0.0, 0.01, 0.02, 0.05]) == 0.01
    # Requested 0.01 s, logs at 100 Hz and 20 Hz: no finer than the 20 Hz log.
    assert cap_fast_step(0.01, [0.01, 0.05]) == 0.05
    assert cap_fast_step(0.1, [0.01, 0.05]) == 0.1
    assert cap_fast_step(0.1, []) == 0.1
    with pytest.raises(ValueError):
        cap_fast_step(0.0, [])
    with pytest.raises(ValueError):
        median_sample_interval_s([1.0])


@pytest.mark.unit
@pytest.mark.req("CONV-11.2-06")
@pytest.mark.req("CONV-3.1-03")
def test_sinusoidal_gain_aggregates_exactly() -> None:
    # Gain g(t) = 3 sin(2 pi t / 0.8 s) - 2 dBi sampled at 100 Hz for 10 s,
    # aggregated onto a 1 s analysis step. Window k holds the samples with
    # t in [k - 0.5, k + 0.5), here 100 samples each away from the ends.
    fast_t = timeline(0.0, 10.0, 0.01)
    gain = 3.0 * np.sin(2 * math.pi * fast_t / 0.8) - 2.0
    analysis_t = timeline(0.0, 10.0, 1.0)
    result = aggregate(fast_t, gain, analysis_t, 1.0, Mean.LINEAR_POWER)
    for k, centre in enumerate(analysis_t):
        members = [
            float(g) for t, g in zip(fast_t, gain, strict=True) if centre - 0.5 <= t < centre + 0.5
        ]
        assert result.count[k] == len(members)
        assert result.minimum[k] == min(members)
        assert result.maximum[k] == max(members)
        # Linear mean: mean of 10^(g/10), back to dB; never the mean of dB values.
        linear = math.fsum(10.0 ** (g / 10.0) for g in members) / len(members)
        assert result.mean[k] == pytest.approx(10.0 * math.log10(linear), abs=1e-12)
        assert result.mean[k] != pytest.approx(math.fsum(members) / len(members), abs=1e-3)
    # Interior windows hold exactly 100 samples; the end windows hold half.
    assert result.count.tolist() == [50] + [100] * 9 + [51]
    # Over a whole number of periods the sinusoid reaches -5 and +1 dBi.
    assert result.minimum[5] == pytest.approx(-5.0, abs=1e-12)
    assert result.maximum[5] == pytest.approx(1.0, abs=1e-12)


@pytest.mark.unit
@pytest.mark.req("CONV-11.2-10")
def test_each_sample_belongs_to_exactly_one_window() -> None:
    # Samples exactly on window edges (k + 0.5) go to the later window.
    fast_t = np.array([-0.5, -0.25, 0.0, 0.5, 0.75, 1.5])
    values = np.arange(6, dtype=float)
    result = aggregate(fast_t, values, timeline(0.0, 2.0, 1.0), 1.0, Mean.ARITHMETIC)
    assert result.count.tolist() == [3, 2, 1]
    assert result.minimum.tolist() == [0.0, 3.0, 5.0]
    assert result.mean.tolist() == [1.0, 3.5, 5.0]


@pytest.mark.unit
@pytest.mark.req("CONV-11.2-10")
@pytest.mark.req("CONV-3.3-03")
def test_missing_or_empty_windows_have_no_aggregate() -> None:
    fast_t = np.array([0.0, 0.1, 1.0, 1.1, 3.0])
    values = np.array([1.0, np.nan, 2.0, 4.0, 5.0])
    result = aggregate(fast_t, values, timeline(0.0, 3.0, 1.0), 1.0, Mean.ARITHMETIC)
    # Step 0 holds a missing sample; step 2 holds none; neither is zero.
    assert np.isnan(result.minimum[0]) and np.isnan(result.mean[0]) and np.isnan(result.maximum[0])
    assert result.mean[1] == 3.0
    assert np.isnan(result.mean[2]) and result.count[2] == 0
    assert result.mean[3] == 5.0


@pytest.mark.unit
def test_aggregate_input_errors() -> None:
    t = np.array([0.0, 1.0])
    with pytest.raises(ValueError, match="same length"):
        aggregate(t, np.zeros(3), t, 1.0, Mean.ARITHMETIC)
    with pytest.raises(ValueError, match="positive"):
        aggregate(t, t, t, 0.0, Mean.ARITHMETIC)
    with pytest.raises(ValueError, match="strictly increasing"):
        aggregate(np.array([1.0, 0.0]), t, t, 1.0, Mean.ARITHMETIC)
    with pytest.raises(ValueError, match="whole multiples"):
        aggregate(t, t, np.array([0.3]), 1.0, Mean.ARITHMETIC)


@pytest.mark.construct
@pytest.mark.req("CONV-11.2-08")
@pytest.mark.req("CONV-11.2-06")
def test_fast_roll_is_visible_in_min_and_max_not_aliased() -> None:
    # An aircraft rolls +/-20 degrees once per second, the same period as the
    # 1 s analysis step, above a ground station directly below. A belly antenna
    # (mounting roll 180) sees the station at theta = |roll|. Sampling only at
    # the analysis instants (decimation) catches every oscillation at roll 0 and
    # reports a constant theta of 0: the oscillation aliases to nothing. The
    # aggregate keeps it: minimum 0 and maximum 20 degrees in every step.
    amplitude = math.radians(20.0)
    fast_t = timeline(0.0, 10.0, 0.01)
    roll = amplitude * np.sin(2 * math.pi * fast_t / 1.0)
    aircraft = geodetic_to_ecef(math.radians(-30.0), math.radians(140.0), 3000.0)
    station = geodetic_to_ecef(math.radians(-30.0), math.radians(140.0), 0.0)
    attitude = Attitude.from_euler_ypr(0.0, 0.0, roll)
    theta = look_angles(
        np.tile(aircraft, (fast_t.size, 1)),
        station,
        aircraft,
        attitude,
        Mounting.from_ypr(0.0, 0.0, math.pi),
    ).theta_rad
    analysis_t = timeline(1.0, 9.0, 1.0)
    result = aggregate(fast_t, theta, analysis_t, 1.0, Mean.ARITHMETIC)
    # Samples at k/4 s hit the extremes (|sin| = 1) and the zero crossings.
    np.testing.assert_allclose(result.maximum, amplitude, atol=1e-9)
    np.testing.assert_allclose(result.minimum, 0.0, atol=1e-9)
    decimated = np.interp(analysis_t, fast_t, theta)
    np.testing.assert_allclose(decimated, 0.0, atol=1e-9)
    # The mean of |roll| over a period is 2A/pi (mean of |sin| is 2/pi).
    np.testing.assert_allclose(result.mean, 2 * amplitude / math.pi, rtol=1e-3)
