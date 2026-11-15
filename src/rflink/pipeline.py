"""Compute a run from a scenario (design doc section 11; decisions 0010 and 0011).

Steps, in the order of design doc 11.2:

1. **Ingest.** Each platform with a log is read through its adapter, with the
   scenario's leap-second table; fixed platforms are converted to ECEF once.
2. **Fast timeline.** The fast step is the scenario's ``fast_step``, or by
   default the slowest log's median sample interval, and never finer than
   it (decision 0010). Fast times are k x step from the epoch.
3. **Fast geometry and terms.** At every fast sample: antenna positions,
   look angles, gains, polarisation loss and free-space loss, then the link
   budget summed per sample (decision 0011).
4. **Analysis timeline.** The analysis step is the scenario's
   ``analysis_step``, or by default the fast step: with free space only
   there is no slow term, so the error budget sets no bound (decision 0011).
5. **Aggregation.** Each analysis step's window [T_k - s/2, T_k + s/2) gives
   the worst, linear-mean and best received power. The worst and best rows
   carry the terms of the sample where they occurred, so they add up. A
   window that is empty or holds a missing sample has no result.

Everything here is deterministic: no wall-clock time, no random numbers and
no unordered iteration reach the results.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import numpy.typing as npt

from rflink import __version__
from rflink.antenna import GainPattern, PatternError, PatternFlag, Polarisation, mismatch_loss_db
from rflink.geometry import (
    Attitude,
    DatumError,
    Mounting,
    antenna_position_ecef,
    antenna_vector_to_ecef,
    geodetic_to_ecef,
    look_angles,
    position_converter,
)
from rflink.ingest import IngestError, Trajectory, ingest_trajectory, scenario_leap_seconds
from rflink.ingest.patterns import load_pattern
from rflink.linkbudget import NoiseModel, Radios, margin_db, received_power_dbm, snr_db
from rflink.propagation import p525
from rflink.results.table import Column, Kind, ResultsTable
from rflink.scenario import Scenario
from rflink.scenario.schema import Antenna, Link, Platform
from rflink.timeline import resample_attitudes, resample_positions
from rflink.timeline.grid import timeline, window_bounds
from rflink.timeline.leapseconds import LeapSecondError, LeapSecondTable
from rflink.timeline.timebase import datetime_to_gps_ns

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

MANIFEST_VERSION = 1

# Row flags (design doc 10.2: flags travel to the results). Pattern flags are
# prefixed tx_ or rx_ by the end they apply to.
FLAG_DESCRIPTIONS: dict[str, str] = {
    "leap_second_assumed": "the row's instant is on or after the leap-second table's expiry and "
    "the scenario assumed no new leap second (decision 0010)",
    "missing_tx_position": "the transmit platform has no position in the window",
    "missing_tx_attitude": "the transmit platform has no attitude in the window",
    "missing_rx_position": "the receive platform has no position in the window",
    "missing_rx_attitude": "the receive platform has no attitude in the window",
    "polarisation_undefined": "a linear polarisation axis lies along the line of sight",
    "coincident_antennas": "the two antennas are at the same point",
    "empty_window": "no fast sample falls in the analysis step's window",
}
_PATTERN_FLAG_TEXT = {
    PatternFlag.OUT_OF_BAND: "the link frequency is outside the pattern's declared band",
    PatternFlag.COARSE_GRID: "the pattern grid is coarser than 5 deg (decision 0012)",
    PatternFlag.APPROXIMATION: "the pattern is reconstructed (for example from two cuts)",
}
for _side, _who in (("tx", "transmit"), ("rx", "receive")):
    for _flag, _text in _PATTERN_FLAG_TEXT.items():
        FLAG_DESCRIPTIONS[f"{_side}_{_flag.value}"] = f"{_who} antenna: {_text}"


class RunError(ValueError):
    """A scenario cannot be run; the message names the platform, link or key involved."""


# --------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class InputFile:
    role: str
    path: Path
    sha256: str
    size_bytes: int


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


@dataclass(frozen=True)
class Track:
    """A platform's reference point and attitude at the fast times."""

    platform_id: str
    ecef_m: FloatArray
    """(M, 3); NaN rows where there is no position."""
    attitude_xyzw: FloatArray
    """(M, 4); NaN rows where there is no attitude."""


@dataclass(frozen=True)
class End:
    """One end of a link: an antenna on a platform."""

    ref: str
    platform_id: str
    antenna: Antenna
    mounting: Mounting
    pattern: GainPattern
    polarisation: Polarisation


@dataclass(frozen=True)
class Timelines:
    epoch_gps_ns: int
    gap_limit_s: float
    fast_step_s: float
    fast_step_source: str
    analysis_step_s: float
    analysis_step_source: str
    median_intervals_s: dict[str, float]
    fast_t_s: FloatArray
    analysis_t_s: FloatArray

    def describe(self) -> dict[str, object]:
        return {
            "gap_limit_s": self.gap_limit_s,
            "fast_step_s": self.fast_step_s,
            "fast_step_source": self.fast_step_source,
            "analysis_step_s": self.analysis_step_s,
            "analysis_step_source": self.analysis_step_source,
            "median_sample_intervals_s": dict(sorted(self.median_intervals_s.items())),
            "first_step_s": float(self.analysis_t_s[0]),
            "last_step_s": float(self.analysis_t_s[-1]),
            "analysis_steps": int(self.analysis_t_s.size),
            "fast_samples": int(self.fast_t_s.size),
        }


def _platform(scenario: Scenario, platform_id: str) -> Platform:
    for platform in scenario.document.platforms:
        if platform.id == platform_id:
            return platform
    raise RunError(f"no platform {platform_id!r}")  # pragma: no cover - loader checks this


def _ingest(
    scenario: Scenario, platforms: list[str], table: LeapSecondTable, epoch_gps_ns: int
) -> dict[str, Trajectory]:
    logs: dict[str, Trajectory] = {}
    for platform_id in platforms:
        platform = _platform(scenario, platform_id)
        if platform.trajectory is None:
            continue
        try:
            logs[platform_id] = ingest_trajectory(
                platform.trajectory,
                platform_id=platform_id,
                epoch_gps_ns=epoch_gps_ns,
                geoid_grids=scenario.document.environment.geoid_grids,
                leap_seconds=table,
            )
        except IngestError as exc:
            raise RunError(f"platform {platform_id!r}: {exc}") from exc
        if logs[platform_id].attitude_xyzw is None:
            raise RunError(
                f"platform {platform_id!r}: its log has no attitude, which antenna gains and "
                "polarisation need (deriving heading from track is not implemented)"
            )
    return logs


def _timelines(scenario: Scenario, logs: dict[str, Trajectory], epoch_gps_ns: int) -> Timelines:
    info = scenario.document.scenario
    if not logs:
        raise RunError(
            "a run needs at least one platform with a log on a link: fixed sites alone have "
            "no time span"
        )
    medians: dict[str, float] = {}
    spans: list[tuple[float, float]] = []
    for platform_id, trajectory in logs.items():
        valid = ~np.isnan(trajectory.ecef_m).any(axis=1)
        if np.count_nonzero(valid) < 2:
            raise RunError(f"platform {platform_id!r}: its log has fewer than two positions")
        # From the exact integer nanoseconds, so a 10 Hz log gives exactly 0.1 s.
        medians[platform_id] = float(np.median(np.diff(trajectory.gps_ns))) / 1e9
        t = trajectory.time_s[valid]
        spans.append((float(t[0]), float(t[-1])))
    slowest = max(medians.values())
    if info.fast_step_s is None:
        fast_step = slowest
        fast_source = "default: the slowest log's median sample interval (decision 0010)"
    else:
        fast_step = max(info.fast_step_s, slowest)
        fast_source = (
            "scenario fast_step"
            if info.fast_step_s >= slowest
            else "scenario fast_step, raised to the slowest log's median sample interval "
            "(decision 0010)"
        )
    if info.analysis_step_s is None:
        analysis_step = fast_step
        analysis_source = (
            "default: the fast step; with free space only there is no slow term (decision 0011)"
        )
    else:
        if info.analysis_step_s < fast_step:
            raise RunError(
                f"scenario.analysis_step ({info.analysis_step_s} s) is finer than the fast step "
                f"({fast_step} s); the analysis step can never be finer (decision 0011)"
            )
        analysis_step = info.analysis_step_s
        analysis_source = "scenario analysis_step"
    start = min(a for a, _ in spans)
    end = max(b for _, b in spans)
    analysis_t = timeline(start, end, analysis_step)
    if analysis_t.size == 0:
        raise RunError(
            f"the logs span {start} s to {end} s, which holds no analysis step of {analysis_step} s"
        )
    k_first = analysis_t[0] / analysis_step
    k_last = analysis_t[-1] / analysis_step
    fast_t = timeline((k_first - 0.5) * analysis_step, (k_last + 0.5) * analysis_step, fast_step)
    fast_t = fast_t[fast_t < (k_last + 0.5) * analysis_step]
    return Timelines(
        epoch_gps_ns=epoch_gps_ns,
        gap_limit_s=info.gap_limit_s,
        fast_step_s=fast_step,
        fast_step_source=fast_source,
        analysis_step_s=analysis_step,
        analysis_step_source=analysis_source,
        median_intervals_s=medians,
        fast_t_s=fast_t,
        analysis_t_s=analysis_t,
    )


def _track(
    scenario: Scenario, platform: Platform, logs: dict[str, Trajectory], timelines: Timelines
) -> Track:
    m = timelines.fast_t_s.size
    if platform.trajectory is not None:
        trajectory = logs[platform.id]
        assert trajectory.attitude_xyzw is not None
        ecef = resample_positions(
            trajectory.time_s, trajectory.ecef_m, timelines.fast_t_s, timelines.gap_limit_s
        )
        attitude = resample_attitudes(
            trajectory.time_s, trajectory.attitude_xyzw, timelines.fast_t_s, timelines.gap_limit_s
        )
        return Track(platform.id, ecef, attitude)
    position = platform.position
    assert position is not None and platform.attitude_ypr_rad is not None
    try:
        converter = position_converter(
            position.crs, position.height_datum, scenario.document.environment.geoid_grids
        )
        lat, lon, h = converter.convert(position.lat_rad, position.lon_rad, position.height_m)
    except DatumError as exc:
        raise RunError(f"platform {platform.id!r}: {exc}") from exc
    point = np.asarray(geodetic_to_ecef(lat, lon, h), dtype=np.float64)
    quat = Attitude.from_euler_ypr(*platform.attitude_ypr_rad).quaternion_xyzw()
    return Track(platform.id, np.tile(point, (m, 1)), np.tile(quat, (m, 1)))


def _end(scenario: Scenario, ref: str, patterns: dict[str, GainPattern]) -> End:
    platform_id, antenna_id = ref.split("/")
    antenna = next(a for a in _platform(scenario, platform_id).antennas if a.id == antenna_id)
    if ref not in patterns:
        try:
            patterns[ref] = load_pattern(antenna.pattern)
        except PatternError as exc:
            raise RunError(f"antenna {ref!r}: {exc}") from exc
    return End(
        ref=ref,
        platform_id=platform_id,
        antenna=antenna,
        mounting=Mounting.from_ypr(*antenna.mounting_ypr_rad),
        pattern=patterns[ref],
        polarisation=Polarisation(antenna.polarisation),
    )


def _radios(link: Link, tx: End, rx: End) -> Radios:
    tx_radio, rx_radio = tx.antenna.radio, rx.antenna.radio
    assert tx_radio is not None and tx_radio.tx_power_dbm is not None and rx_radio is not None
    noise = None
    if rx_radio.sensitivity_dbm is None:
        assert rx_radio.noise_figure_db is not None and rx_radio.bandwidth_hz is not None
        assert rx_radio.antenna_temperature_k is not None
        noise = NoiseModel.build(
            rx_radio.antenna_temperature_k,
            rx_radio.feeder_temperature_k,
            rx_radio.feeder_loss_db,
            rx_radio.noise_figure_db,
            rx_radio.bandwidth_hz,
        )
    return Radios(
        tx_power_dbm=tx_radio.tx_power_dbm,
        tx_feeder_loss_db=tx_radio.feeder_loss_db,
        rx_feeder_loss_db=rx_radio.feeder_loss_db,
        noise=noise,
        required_snr_db=rx_radio.required_snr_db if noise is not None else None,
        sensitivity_dbm=rx_radio.sensitivity_dbm,
    )


def _check_models(link: Link) -> None:
    primary = link.propagation.primary
    if primary.model != p525.MODEL_ID or link.propagation.additional:
        raise RunError(
            f"link {link.id!r}: only free space ({p525.MODEL_ID}, no additional models) can be "
            f"run in this version; {primary.model!r} and terrain models arrive in Stages 7 to 9"
        )
    if primary.time_percent is not None:
        raise RunError(
            f"link {link.id!r}: {p525.MODEL_ID} has no time percentage; remove time_percent"
        )


# --------------------------------------------------------------------------
# Fast samples and aggregation
# --------------------------------------------------------------------------


@dataclass
class FastTerms:
    """Per-sample terms of one link at the fast times (NaN where missing)."""

    range_m: FloatArray
    tx_theta_rad: FloatArray
    tx_phi_rad: FloatArray
    rx_theta_rad: FloatArray
    rx_phi_rad: FloatArray
    tx_gain_dbi: FloatArray
    rx_gain_dbi: FloatArray
    polarisation_loss_db: FloatArray
    free_space_loss_db: FloatArray
    basic_loss_db: FloatArray
    rx_power_dbm: FloatArray
    reasons: dict[str, BoolArray] = field(default_factory=dict)


def fast_terms(
    tx: End, rx: End, tx_track: Track, rx_track: Track, frequency_hz: float, radios: Radios
) -> FastTerms:
    """Every fast-rate term of a link (design doc 11.2 step 3; decision 0011)."""
    m = tx_track.ecef_m.shape[0]

    def nan() -> FloatArray:
        return np.full(m, np.nan)

    terms = FastTerms(
        range_m=nan(),
        tx_theta_rad=nan(),
        tx_phi_rad=nan(),
        rx_theta_rad=nan(),
        rx_phi_rad=nan(),
        tx_gain_dbi=nan(),
        rx_gain_dbi=nan(),
        polarisation_loss_db=nan(),
        free_space_loss_db=nan(),
        basic_loss_db=nan(),
        rx_power_dbm=nan(),
    )
    reasons = {
        "missing_tx_position": np.isnan(tx_track.ecef_m).any(axis=1),
        "missing_tx_attitude": np.isnan(tx_track.attitude_xyzw).any(axis=1),
        "missing_rx_position": np.isnan(rx_track.ecef_m).any(axis=1),
        "missing_rx_attitude": np.isnan(rx_track.attitude_xyzw).any(axis=1),
    }
    valid = ~np.logical_or.reduce(list(reasons.values()))
    idx = np.flatnonzero(valid)
    reasons["polarisation_undefined"] = np.zeros(m, dtype=bool)
    reasons["coincident_antennas"] = np.zeros(m, dtype=bool)
    terms.reasons = reasons
    if idx.size == 0:
        return terms
    tx_ref, rx_ref = tx_track.ecef_m[idx], rx_track.ecef_m[idx]
    tx_att = Attitude.from_quaternion_xyzw(tx_track.attitude_xyzw[idx])
    rx_att = Attitude.from_quaternion_xyzw(rx_track.attitude_xyzw[idx])
    tx_ant = antenna_position_ecef(tx_ref, tx_att, tx.antenna.lever_arm_body_m)
    rx_ant = antenna_position_ecef(rx_ref, rx_att, rx.antenna.lever_arm_body_m)
    delta = rx_ant - tx_ant
    distance = np.linalg.norm(delta, axis=1)
    tx_look = look_angles(tx_ant, rx_ant, tx_ref, tx_att, tx.mounting)
    rx_look = look_angles(rx_ant, tx_ant, rx_ref, rx_att, rx.mounting)
    with np.errstate(invalid="ignore", divide="ignore"):
        unit = delta / distance[:, None]

    def axis(end: End, ref: FloatArray, att: Attitude) -> FloatArray | None:
        if not end.polarisation.is_linear:
            return None
        return antenna_vector_to_ecef(end.polarisation.reference_axis, ref, att, end.mounting)

    cap = min(tx.antenna.cross_polar_limit_db, rx.antenna.cross_polar_limit_db)
    pol = mismatch_loss_db(
        tx.polarisation,
        axis(tx, tx_ref, tx_att),
        rx.polarisation,
        axis(rx, rx_ref, rx_att),
        unit,
        cap,
    )
    fsl = p525.free_space_loss_db(distance, frequency_hz)
    g_tx = tx.pattern.gain_dbi(tx_look.theta_rad, tx_look.phi_rad)
    g_rx = rx.pattern.gain_dbi(rx_look.theta_rad, rx_look.phi_rad)
    terms.range_m[idx] = distance
    terms.tx_theta_rad[idx] = tx_look.theta_rad
    terms.tx_phi_rad[idx] = tx_look.phi_rad
    terms.rx_theta_rad[idx] = rx_look.theta_rad
    terms.rx_phi_rad[idx] = rx_look.phi_rad
    terms.tx_gain_dbi[idx] = g_tx
    terms.rx_gain_dbi[idx] = g_rx
    terms.polarisation_loss_db[idx] = pol
    terms.free_space_loss_db[idx] = fsl
    terms.basic_loss_db[idx] = fsl
    terms.rx_power_dbm[idx] = received_power_dbm(radios, g_tx, fsl, pol, g_rx)
    reasons["coincident_antennas"][idx] = ~(distance > 0.0)
    reasons["polarisation_undefined"][idx] = np.isnan(pol) & (distance > 0.0)
    return terms


# Terms stored for the worst and best samples, as (column stem, unit suffix, FastTerms field).
_SAMPLE_TERMS = (
    ("range", "m", "range_m"),
    ("tx_gain", "dbi", "tx_gain_dbi"),
    ("rx_gain", "dbi", "rx_gain_dbi"),
    ("polarisation_loss", "db", "polarisation_loss_db"),
    ("free_space_loss", "db", "free_space_loss_db"),
    ("basic_loss", "db", "basic_loss_db"),
    ("tx_theta", "rad", "tx_theta_rad"),
    ("tx_phi", "rad", "tx_phi_rad"),
    ("rx_theta", "rad", "rx_theta_rad"),
    ("rx_phi", "rad", "rx_phi_rad"),
)


@dataclass(frozen=True)
class LinkRows:
    """Aggregated rows of one link: column name -> values, plus flags."""

    values: dict[str, npt.NDArray[np.generic]]
    flags: tuple[tuple[str, ...], ...]


def aggregate_link(
    terms: FastTerms,
    radios: Radios,
    timelines: Timelines,
    constant_flags: frozenset[str],
    row_flags: Callable[[FloatArray], list[set[str]]],
) -> LinkRows:
    """Worst, linear-mean and best per analysis step from per-sample sums (decision 0011)."""
    fast_t, analysis_t = timelines.fast_t_s, timelines.analysis_t_s
    lo, hi = window_bounds(fast_t, analysis_t, timelines.analysis_step_s)
    n = analysis_t.size
    p = terms.rx_power_dbm
    at_min = np.full(n, -1, dtype=np.int64)
    at_max = np.full(n, -1, dtype=np.int64)
    mean_dbm = np.full(n, np.nan)
    flags = row_flags(analysis_t)
    for i in range(n):
        window = p[lo[i] : hi[i]]
        if window.size == 0:
            flags[i].add("empty_window")
            continue
        if np.any(np.isnan(window)):
            for name, mask in terms.reasons.items():
                if np.any(mask[lo[i] : hi[i]]):
                    flags[i].add(name)
            continue
        at_min[i] = lo[i] + int(np.argmin(window))
        at_max[i] = lo[i] + int(np.argmax(window))
        # Mean in linear watts (design doc 3.1: dB values are never averaged).
        total_w = math.fsum(np.power(10.0, window / 10.0) * 1e-3)
        mean_dbm[i] = 10.0 * math.log10(total_w / window.size / 1e-3) if total_w > 0 else -math.inf
    has = at_min >= 0

    def pick(series: FloatArray, where: npt.NDArray[np.int64]) -> FloatArray:
        out = np.full(n, np.nan)
        out[has] = series[where[has]]
        return out

    min_dbm, max_dbm = pick(p, at_min), pick(p, at_max)

    def const(value: float | None) -> FloatArray:
        return np.full(n, np.nan if value is None else value)

    values: dict[str, npt.NDArray[np.generic]] = {
        "step": np.rint(analysis_t / timelines.analysis_step_s).astype(np.int64),
        "time_s": analysis_t.copy(),
        "samples": (hi - lo).astype(np.int64),
        "rx_power_min_dbm": min_dbm,
        "rx_power_mean_dbm": np.where(has, mean_dbm, np.nan),
        "rx_power_max_dbm": max_dbm,
    }
    for stat in ("min", "mean", "max"):
        snr = snr_db(radios, values[f"rx_power_{stat}_dbm"])
        values[f"snr_{stat}_db"] = const(None) if snr is None else snr
    for stat in ("min", "mean", "max"):
        values[f"margin_{stat}_db"] = margin_db(radios, values[f"rx_power_{stat}_dbm"])
    noise = radios.noise
    values["noise_power_dbm"] = const(None if noise is None else noise.noise_power_dbm)
    values["system_noise_temperature_k"] = const(
        None if noise is None else noise.system_temperature_k
    )
    values["tx_power_dbm"] = const(radios.tx_power_dbm)
    values["tx_feeder_loss_db"] = const(radios.tx_feeder_loss_db)
    values["rx_feeder_loss_db"] = const(radios.rx_feeder_loss_db)
    for label, where in (("min", at_min), ("max", at_max)):
        values[f"time_at_{label}_s"] = pick(fast_t, where)
        for stem, unit, attr in _SAMPLE_TERMS:
            values[f"{stem}_at_{label}_{unit}"] = pick(getattr(terms, attr), where)
    flag_rows = tuple(tuple(sorted(constant_flags | row)) for row in flags)
    return LinkRows(values, flag_rows)


# Column order and descriptions of the results file (design doc 13.1).
_COLUMN_DOCS: dict[str, str] = {
    "link_id": "link identifier from the scenario",
    "step": "analysis step index k; the step's time is k x analysis_step",
    "time_s": "analysis step centre T_k, seconds from the scenario epoch",
    "samples": "fast samples in the step's window [T_k - step/2, T_k + step/2)",
    "rx_power_min_dbm": "worst received power at the receiver input in the window",
    "rx_power_mean_dbm": "mean received power in the window, averaged in watts",
    "rx_power_max_dbm": "best received power at the receiver input in the window",
    "snr_min_db": "SNR at the worst sample (null in sensitivity mode)",
    "snr_mean_db": "SNR of the mean received power (null in sensitivity mode)",
    "snr_max_db": "SNR at the best sample (null in sensitivity mode)",
    "margin_min_db": "margin at the worst sample",
    "margin_mean_db": "margin of the mean received power",
    "margin_max_db": "margin at the best sample",
    "noise_power_dbm": "receiver noise k T_sys B (null in sensitivity mode)",
    "system_noise_temperature_k": "T_sys at the antenna terminals (null in sensitivity mode)",
    "tx_power_dbm": "transmitter output power",
    "tx_feeder_loss_db": "transmit feeder loss",
    "rx_feeder_loss_db": "receive feeder loss",
    "time_at_min_s": "time of the worst sample",
    "time_at_max_s": "time of the best sample",
}
for _label, _what in (("min", "worst"), ("max", "best")):
    for _stem, _unit, _attr in _SAMPLE_TERMS:
        _COLUMN_DOCS[f"{_stem}_at_{_label}_{_unit}"] = (
            f"{_stem.replace('_', ' ')} at the {_what} sample"
        )
_COLUMN_DOCS["flags"] = "flags that apply to the row (see the manifest for their meaning)"
_ORDER = [
    "link_id",
    "step",
    "time_s",
    "samples",
    "rx_power_min_dbm",
    "rx_power_mean_dbm",
    "rx_power_max_dbm",
    "snr_min_db",
    "snr_mean_db",
    "snr_max_db",
    "margin_min_db",
    "margin_mean_db",
    "margin_max_db",
    "noise_power_dbm",
    "system_noise_temperature_k",
    "tx_power_dbm",
    "tx_feeder_loss_db",
    "rx_feeder_loss_db",
]
for _label in ("min", "max"):
    _ORDER.append(f"time_at_{_label}_s")
    _ORDER += [f"{stem}_at_{_label}_{unit}" for stem, unit, _ in _SAMPLE_TERMS]
_ORDER.append("flags")
RESULT_COLUMNS: tuple[str, ...] = tuple(_ORDER)


def _table(link_id: str, rows: LinkRows) -> ResultsTable:
    n = len(rows.flags)
    columns: list[Column] = []
    for name in RESULT_COLUMNS:
        doc = _COLUMN_DOCS[name]
        if name == "link_id":
            columns.append(Column(name, Kind.STRING, np.array([link_id] * n, dtype=object), doc))
        elif name == "flags":
            columns.append(Column(name, Kind.FLAGS, rows.flags, doc))
        elif name in ("step", "samples"):
            columns.append(Column(name, Kind.INT64, rows.values[name], doc))
        else:
            columns.append(Column(name, Kind.FLOAT64, rows.values[name], doc))
    return ResultsTable(tuple(columns))


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RunOutput:
    table: ResultsTable
    manifest: dict[str, object]
    """Everything except the run time and the results file hash, added when stored."""
    run_id: str


def software_versions() -> dict[str, str]:
    """Versions that determine the results (design doc 13.1). Module attributes, not
    package metadata, so the frozen executable reports the same values."""
    import numpy
    import pydantic
    import pyproj
    import scipy

    versions = {
        "rflink": __version__,
        "python": ".".join(str(v) for v in sys.version_info[:3]),
        "numpy": numpy.__version__,
        "scipy": scipy.__version__,
        "pyproj": pyproj.__version__,
        "proj": pyproj.proj_version_str,
        "pydantic": pydantic.VERSION,
    }
    try:
        import importlib

        versions["pyarrow"] = str(importlib.import_module("pyarrow").__version__)
    except ImportError:
        versions["pyarrow"] = "not installed"
    return versions


def _pattern_info(pattern: GainPattern) -> dict[str, object]:
    info = pattern.info
    return {
        "name": info.name,
        "quantity": info.quantity.value,
        "provenance": info.provenance.value,
        "frequency_hz": info.frequency_hz,
        "band_hz": None if info.band is None else [info.band.low_hz, info.band.high_hz],
        "approximation": info.approximation,
        "sha256": info.sha256,
    }


def compute_run(scenario: Scenario) -> RunOutput:
    """Compute every link of a scenario (see the module docstring)."""
    doc = scenario.document
    for link in doc.links:
        _check_models(link)
    try:
        table = scenario_leap_seconds(scenario)
        epoch_gps_ns = datetime_to_gps_ns(doc.scenario.epoch_utc, table)
    except LeapSecondError as exc:
        raise RunError(f"scenario.leap_seconds / epoch_utc: {exc}") from exc
    on_links = sorted({ref.split("/")[0] for link in doc.links for ref in (link.tx, link.rx)})
    logs = _ingest(scenario, on_links, table, epoch_gps_ns)
    timelines = _timelines(scenario, logs, epoch_gps_ns)
    tracks = {pid: _track(scenario, _platform(scenario, pid), logs, timelines) for pid in on_links}
    patterns: dict[str, GainPattern] = {}
    expiry_ns = table.expiry_gps_ns()
    assumption_used = table.assume_none_after_expiry and (
        epoch_gps_ns >= expiry_ns
        or any(bool(t.provenance.get("leap_second_assumption_used")) for t in logs.values())
    )

    def row_flags(analysis_t: FloatArray) -> list[set[str]]:
        rows: list[set[str]] = [set() for _ in range(analysis_t.size)]
        if assumption_used:
            instants = epoch_gps_ns + np.rint(analysis_t * 1e9).astype(np.int64)
            for i in np.flatnonzero(instants >= expiry_ns):
                rows[i].add("leap_second_assumed")
        return rows

    tables: list[ResultsTable] = []
    link_records: list[dict[str, object]] = []
    for link in doc.links:
        tx = _end(scenario, link.tx, patterns)
        rx = _end(scenario, link.rx, patterns)
        radios = _radios(link, tx, rx)
        terms = fast_terms(
            tx, rx, tracks[tx.platform_id], tracks[rx.platform_id], link.frequency_hz, radios
        )
        constant = frozenset(
            {f"tx_{f.value}" for f in tx.pattern.flags(link.frequency_hz)}
            | {f"rx_{f.value}" for f in rx.pattern.flags(link.frequency_hz)}
        )
        rows = aggregate_link(terms, radios, timelines, constant, row_flags)
        tables.append(_table(link.id, rows))
        link_records.append(
            {
                "id": link.id,
                "tx": link.tx,
                "rx": link.rx,
                "frequency_hz": link.frequency_hz,
                "margin_mode": radios.margin_mode,
                "required_snr_db": radios.required_snr_db,
                "sensitivity_dbm": radios.sensitivity_dbm,
                "noise": None
                if radios.noise is None
                else {
                    "system_temperature_k": radios.noise.system_temperature_k,
                    "bandwidth_hz": radios.noise.bandwidth_hz,
                    "noise_power_dbm": radios.noise.noise_power_dbm,
                },
                "cross_polar_cap_db": min(
                    tx.antenna.cross_polar_limit_db, rx.antenna.cross_polar_limit_db
                ),
                "propagation": {
                    "primary": {
                        "model": p525.MODEL_ID,
                        "standard": p525.STANDARD,
                        "implementation": p525.IMPLEMENTATION,
                        "time_percent": None,
                        "rate": "fast (decision 0011)",
                    },
                    "additional": [],
                },
                "tx_pattern": _pattern_info(tx.pattern),
                "rx_pattern": _pattern_info(rx.pattern),
            }
        )
    results = ResultsTable.concat(tables)

    inputs: list[InputFile] = []
    scenario_sha, scenario_size = _hash_file(scenario.source)
    for platform_id, trajectory in sorted(logs.items()):
        src = trajectory.source
        inputs.append(InputFile(f"log {platform_id}", src.path, src.sha256, src.size_bytes))
    for ref, pattern in sorted(patterns.items()):
        if pattern.info.sha256 is not None:
            path = Path(pattern.info.name)
            inputs.append(InputFile(f"pattern {ref}", path, *_hash_file(path)))
    for name, path in sorted(doc.environment.geoid_grids.items()):
        if path.is_file():
            inputs.append(InputFile(f"geoid grid {name}", path, *_hash_file(path)))
    if doc.scenario.leap_seconds.file is not None:
        path = doc.scenario.leap_seconds.file
        inputs.append(InputFile("leap seconds", path, *_hash_file(path)))
    versions = software_versions()
    identity = {
        "manifest_version": MANIFEST_VERSION,
        "scenario_sha256": scenario_sha,
        "inputs": [[f.role, f.sha256] for f in inputs],
        "software": versions,
    }
    inputs_sha256 = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    run_id = inputs_sha256[:16]
    manifest: dict[str, object] = {
        "manifest_version": MANIFEST_VERSION,
        "run_id": run_id,
        "inputs_sha256": inputs_sha256,
        "software": versions,
        "scenario": {
            "path": str(scenario.source),
            "sha256": scenario_sha,
            "size_bytes": scenario_size,
            "name": doc.scenario.name,
            "epoch_utc": doc.scenario.epoch_utc.isoformat().replace("+00:00", "Z"),
            "text": scenario.source.read_text(encoding="utf-8"),
        },
        "inputs": [
            {"role": f.role, "path": str(f.path), "sha256": f.sha256, "size_bytes": f.size_bytes}
            for f in inputs
        ],
        "timeline": timelines.describe(),
        "leap_seconds": {**table.describe(), "assumption_used": assumption_used},
        "platforms": [
            {
                "id": pid,
                "kind": "log" if pid in logs else "fixed",
                "provenance": logs[pid].provenance if pid in logs else None,
            }
            for pid in on_links
        ],
        "links": link_records,
        "flags": dict(sorted(FLAG_DESCRIPTIONS.items())),
        "columns": {c.name: c.description for c in results.columns},
    }
    return RunOutput(results, manifest, run_id)
