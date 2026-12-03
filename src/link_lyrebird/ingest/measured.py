"""Recorded signal levels of a link (design doc 6.1; decision 0023).

A measured log is a CSV file in the layout rules of
:mod:`link_lyrebird.ingest.csv_generic`, with one time column and one value
column declared in the scenario. The raw file is read once, hashed and never
written. An empty or ``nan`` cell is a missing value.

The samples of each analysis step's window are reduced to their smallest,
linear-mean and largest value, over the same window as the prediction. Power
is averaged in watts and SNR as a ratio (design doc 3.1). A step with no
sample is null: measured values are never interpolated or held.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from link_lyrebird.ingest.csv_generic import _column, _numbers, _read_table, read_time_column
from link_lyrebird.ingest.trajectory import FloatArray, IntArray, RawSource, read_raw
from link_lyrebird.scenario.schema import Measured
from link_lyrebird.timeline.grid import window_bounds
from link_lyrebird.timeline.leapseconds import LeapSecondTable
from link_lyrebird.timeline.timebase import internal_time_s
from link_lyrebird.units import dbw_to_dbm


@dataclass(frozen=True)
class MeasuredSeries:
    """Measured samples that have a value, in time order.

    ``level`` is dBm at the receiver input for quantity ``rx_power`` and dB
    for ``snr``; ``time_s`` is seconds from the scenario epoch.
    """

    quantity: str
    time_s: FloatArray
    level: FloatArray
    source: RawSource
    rows: int
    last_gps_ns: int


@dataclass(frozen=True)
class MeasuredSteps:
    """Measured samples reduced onto the analysis steps; NaN where a step has none."""

    samples: IntArray
    low: FloatArray
    mean: FloatArray
    high: FloatArray


def read_measured(
    config: Measured, *, epoch_gps_ns: int, leap_seconds: LeapSecondTable
) -> MeasuredSeries:
    """Read a link's measured log."""
    path = config.path
    data, source = read_raw(path)
    header, rows, lines = _read_table(data, path)
    gps_ns = read_time_column(header, rows, lines, config.time, config, path, leap_seconds)
    name = config.value.column
    level = _numbers(_column(header, rows, name, path), name, path, lines)
    if config.value.unit == "dBW":
        level = np.asarray(dbw_to_dbm(level), dtype=np.float64)
    valid = ~np.isnan(level)
    time_s = internal_time_s(gps_ns, epoch_gps_ns)
    return MeasuredSeries(
        config.value.quantity, time_s[valid], level[valid], source, len(rows), int(gps_ns[-1])
    )


def aggregate_measured(
    series: MeasuredSeries, analysis_t_s: FloatArray, analysis_step_s: float
) -> MeasuredSteps:
    """Reduce the samples onto the steps' windows (see the module docstring)."""
    lo, hi = window_bounds(series.time_s, analysis_t_s, analysis_step_s)
    n = analysis_t_s.size
    low, mean, high = (np.full(n, np.nan) for _ in range(3))
    # The reference of the level (1 mW or a ratio of 1) cancels in the mean.
    linear = np.power(10.0, series.level / 10.0)
    for i in np.flatnonzero(hi > lo).tolist():
        a, b = int(lo[i]), int(hi[i])
        low[i] = series.level[a:b].min()
        high[i] = series.level[a:b].max()
        mean[i] = 10.0 * math.log10(math.fsum(linear[a:b]) / (b - a))
    return MeasuredSteps((hi - lo).astype(np.int64), low, mean, high)
