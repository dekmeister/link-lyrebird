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

Steps 3 to 5 run in chunks of consecutive analysis steps, one task per link
per chunk, in one process or several (:mod:`link_lyrebird.execution`; decision
0022). The chunks are the same however many processes there are.

Everything here is deterministic: no wall-clock time, no random numbers and
no unordered iteration reach the results.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

import numpy as np
import numpy.typing as npt

from link_lyrebird import __version__
from link_lyrebird.antenna import (
    GainPattern,
    PatternError,
    PatternFlag,
    Polarisation,
    mismatch_loss_db,
)
from link_lyrebird.execution import TaskRunner, WorkerError, default_jobs
from link_lyrebird.geometry import (
    Attitude,
    DatumError,
    GeoidGrid,
    Mounting,
    antenna_position_ecef,
    antenna_vector_to_ecef,
    ecef_to_geodetic,
    geodesic_direct,
    geodesic_inverse,
    geodetic_to_ecef,
    look_angles,
    position_converter,
)
from link_lyrebird.geometry.clearance import (
    earth_bulge_m,
    effective_radius_m,
    first_fresnel_radius_m,
    ray_height_m,
)
from link_lyrebird.geometry.profile import Profile
from link_lyrebird.ingest import IngestError, Trajectory, ingest_trajectory, scenario_leap_seconds
from link_lyrebird.ingest.dem import TerrainError
from link_lyrebird.ingest.measured import MeasuredSeries, aggregate_measured, read_measured
from link_lyrebird.ingest.patterns import load_pattern
from link_lyrebird.linkbudget import NoiseModel, Radios, margin_db, received_power_dbm, snr_db
from link_lyrebird.propagation import itm, p525, two_ray
from link_lyrebird.propagation.model import (
    Default,
    OutOfEnvelopeError,
    PathInputs,
    PropagationModel,
    check_envelope,
)
from link_lyrebird.propagation.registry import PlannedModel, get_model
from link_lyrebird.results.display import marginal_limit_db
from link_lyrebird.results.display_data import buildings_table, patterns_table
from link_lyrebird.results.profiles import ProfileRows, ProfileSpool
from link_lyrebird.results.table import Column, Kind, ResultsTable
from link_lyrebird.scenario import Scenario
from link_lyrebird.scenario.loader import SELECTION_KEYS
from link_lyrebird.scenario.schema import Antenna, Link, ModelSelection, Platform
from link_lyrebird.terrain import Terrain, open_terrain
from link_lyrebird.timeline import resample_attitudes, resample_positions
from link_lyrebird.timeline.grid import timeline, window_bounds
from link_lyrebird.timeline.leapseconds import LeapSecondError, LeapSecondTable
from link_lyrebird.timeline.timebase import datetime_to_gps_ns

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
    "model_not_computed": "a slow model gave no result for the step (see its flags)",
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


@dataclass(frozen=True)
class FastStep:
    step_s: float
    source: str
    median_intervals_s: dict[str, float]
    start_s: float
    end_s: float


def _fast_step(scenario: Scenario, logs: dict[str, Trajectory]) -> FastStep:
    """The fast step and the logs' common span (decision 0010)."""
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
    return FastStep(
        fast_step,
        fast_source,
        medians,
        min(a for a, _ in spans),
        max(b for _, b in spans),
    )


def _timelines(
    scenario: Scenario,
    fast: FastStep,
    epoch_gps_ns: int,
    default_analysis: tuple[float, str] | None = None,
) -> Timelines:
    """Fast and analysis timelines (decisions 0010, 0011).

    ``default_analysis`` is the analysis step and its source to use when the
    scenario gives none (the terrain limit); without it the default is the fast
    step, which is right with free space only.
    """
    info = scenario.document.scenario
    fast_step = fast.step_s
    if info.analysis_step_s is None:
        if default_analysis is None:
            analysis_step = fast_step
            analysis_source = (
                "default: the fast step; with free space only there is no slow term (decision 0011)"
            )
        else:
            analysis_step, analysis_source = default_analysis
    else:
        if info.analysis_step_s < fast_step:
            raise RunError(
                f"scenario.analysis_step ({info.analysis_step_s} s) is finer than the fast step "
                f"({fast_step} s); the analysis step can never be finer (decision 0011)"
            )
        analysis_step = info.analysis_step_s
        analysis_source = "scenario analysis_step"
    start, end = fast.start_s, fast.end_s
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
        fast_step_source=fast.source,
        analysis_step_s=analysis_step,
        analysis_step_source=analysis_source,
        median_intervals_s=fast.median_intervals_s,
        fast_t_s=fast_t,
        analysis_t_s=analysis_t,
    )


def _track(
    scenario: Scenario,
    platform: Platform,
    logs: dict[str, Trajectory],
    timelines: Timelines,
    times_s: FloatArray | None = None,
) -> Track:
    """A platform at the fast times, or at ``times_s`` (the analysis step centres)."""
    times = timelines.fast_t_s if times_s is None else times_s
    m = times.size
    if platform.trajectory is not None:
        trajectory = logs[platform.id]
        assert trajectory.attitude_xyzw is not None
        ecef = resample_positions(
            trajectory.time_s, trajectory.ecef_m, times, timelines.gap_limit_s
        )
        attitude = resample_attitudes(
            trajectory.time_s, trajectory.attitude_xyzw, times, timelines.gap_limit_s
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


@dataclass(frozen=True)
class Selected:
    """A model chosen for a link, with the scenario's selection of it."""

    model: PropagationModel
    selection: ModelSelection


def _models(link: Link) -> list[Selected]:
    """The link's primary model first, then its additive models (design doc 10.3)."""
    chosen = [link.propagation.primary, *link.propagation.additional]
    out: list[Selected] = []
    for selection in chosen:
        model = get_model(selection.model)  # the loader checked the identifier
        if isinstance(model, PlannedModel):
            raise RunError(
                f"link {link.id!r}: model {model.id!r} is not implemented until Stage {model.stage}"
            )
        out.append(Selected(model, selection))
    return out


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
    ground_reflection_loss_db: FloatArray
    tx_reflection_gain_dbi: FloatArray
    rx_reflection_gain_dbi: FloatArray
    reasons: dict[str, BoolArray] = field(default_factory=dict)
    """Why a sample is missing; a step with a missing sample gets the names as flags."""
    notes: dict[str, BoolArray] = field(default_factory=dict)
    """Conditions on computed samples; a step gets the name as a flag if any of its
    samples has it (decision 0021: two_ray_flat_earth)."""


@dataclass(frozen=True)
class Reflection:
    """A link's two-ray selection, resolved for :func:`fast_terms` (decision 0021)."""

    polarisation: Literal["horizontal", "vertical"]
    permittivity: float
    conductivity_s_per_m: float
    surface_msl_m: float
    """Height of the flat reflecting surface above mean sea level of ``geoid``."""
    geoid: GeoidGrid
    effective_radius_m: float
    """k R1, for the curvature check only."""


def _reflection(
    chosen: list[Selected], geoid_grids: dict[str, Path], k_factor: float
) -> Reflection | None:
    """The link's two-ray selection, or None if it has none."""
    for selected in chosen:
        if selected.model.id != two_ray.MODEL_ID:
            continue
        sel = selected.selection
        # The loader requires every key (TwoRay.parameters).
        assert sel.polarisation is not None and sel.msl_datum is not None
        assert sel.ground_permittivity is not None
        assert sel.ground_conductivity_s_per_m is not None
        assert sel.reflecting_surface_height_m is not None
        return Reflection(
            sel.polarisation,
            sel.ground_permittivity,
            sel.ground_conductivity_s_per_m,
            sel.reflecting_surface_height_m,
            GeoidGrid(geoid_grids[sel.msl_datum], sel.msl_datum),
            effective_radius_m(k_factor),
        )
    return None


def fast_terms(
    tx: End,
    rx: End,
    tx_track: Track,
    rx_track: Track,
    frequency_hz: float,
    radios: Radios,
    reflection: Reflection | None = None,
) -> FastTerms:
    """Every fast-rate term of a link (design doc 11.2 step 3; decision 0011).

    With ``reflection``, the two-ray ground reflection is added to the
    free-space loss at every sample (decision 0021).
    """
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
        ground_reflection_loss_db=nan(),
        tx_reflection_gain_dbi=nan(),
        rx_reflection_gain_dbi=nan(),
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
    if reflection is not None:
        for name in ("two_ray_null", "two_ray_below_surface", "two_ray_polarisation_unsupported"):
            reasons[name] = np.zeros(m, dtype=bool)
        terms.notes["two_ray_flat_earth"] = np.zeros(m, dtype=bool)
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
    basic = fsl
    if reflection is not None:
        ground = _two_ray_terms(
            reflection, tx, rx, tx_ref, rx_ref, tx_track.attitude_xyzw[idx],
            rx_track.attitude_xyzw[idx], tx_ant, rx_ant, g_tx, g_rx, frequency_hz,
        )  # fmt: skip
        terms.ground_reflection_loss_db[idx] = ground.loss_db
        terms.tx_reflection_gain_dbi[idx] = ground.tx_gain_dbi
        terms.rx_reflection_gain_dbi[idx] = ground.rx_gain_dbi
        for name, mask in ground.reasons.items():
            reasons[name][idx] = mask
        terms.notes["two_ray_flat_earth"][idx] = ground.flat_earth
        basic = fsl + ground.loss_db
    terms.basic_loss_db[idx] = basic
    terms.rx_power_dbm[idx] = received_power_dbm(radios, g_tx, basic, pol, g_rx)
    reasons["coincident_antennas"][idx] = ~(distance > 0.0)
    reasons["polarisation_undefined"][idx] = np.isnan(pol) & (distance > 0.0)
    return terms


@dataclass(frozen=True)
class _GroundRay:
    loss_db: FloatArray
    """A_2ray, NaN where it has no value."""
    tx_gain_dbi: FloatArray
    rx_gain_dbi: FloatArray
    reasons: dict[str, BoolArray]
    flat_earth: BoolArray


def _two_ray_terms(
    reflection: Reflection,
    tx: End,
    rx: End,
    tx_ref: FloatArray,
    rx_ref: FloatArray,
    tx_q_xyzw: FloatArray,
    rx_q_xyzw: FloatArray,
    tx_ant: FloatArray,
    rx_ant: FloatArray,
    g_tx_direct: FloatArray,
    g_rx_direct: FloatArray,
    frequency_hz: float,
) -> _GroundRay:
    """The two-ray term at each fast sample (decision 0021; ``propagation.two_ray``).

    Heights above the reflecting surface: each antenna's ellipsoidal height
    minus (surface height + N) at its ground point. Ground distance: the WGS 84
    geodesic between the ground points (as for every model, design doc 4.1).
    The reflection point lies on that geodesic at d_1 from the transmit end, on
    the surface; each antenna's gain toward it comes from its pattern through
    the Stage 3 look angles.
    """
    n = tx_ant.shape[0]
    tx_lat, tx_lon, tx_h = ecef_to_geodetic(tx_ant)
    rx_lat, rx_lon, rx_h = ecef_to_geodetic(rx_ant)
    try:
        h1 = tx_h - (reflection.surface_msl_m + reflection.geoid.undulation_m(tx_lat, tx_lon))
        h2 = rx_h - (reflection.surface_msl_m + reflection.geoid.undulation_m(rx_lat, rx_lon))
    except DatumError as exc:
        raise RunError(f"two_ray: {exc}") from exc
    inverse = geodesic_inverse(tx_lat, tx_lon, rx_lat, rx_lon)
    d = np.asarray(inverse.distance_m, dtype=np.float64)
    circular = not (tx.polarisation.is_linear and rx.polarisation.is_linear)
    below = ~((h1 > 0.0) & (h2 > 0.0))
    usable = ~below & (not circular)
    loss = np.full(n, np.nan)
    g_tx_r = np.full(n, np.nan)
    g_rx_r = np.full(n, np.nan)
    flat_earth = np.zeros(n, dtype=bool)
    null = np.zeros(n, dtype=bool)
    k = np.flatnonzero(usable)
    if k.size:
        geometry = two_ray.flat_geometry(d[k], h1[k], h2[k])
        spec_lat, spec_lon, _ = geodesic_direct(
            tx_lat[k], tx_lon[k], inverse.azimuth1_rad[k], geometry.reflection_distance_m
        )
        spec_h = reflection.surface_msl_m + reflection.geoid.undulation_m(spec_lat, spec_lon)
        spec = geodetic_to_ecef(spec_lat, spec_lon, spec_h)
        tx_att = Attitude.from_quaternion_xyzw(tx_q_xyzw[k])
        rx_att = Attitude.from_quaternion_xyzw(rx_q_xyzw[k])
        tx_look = look_angles(tx_ant[k], spec, tx_ref[k], tx_att, tx.mounting)
        rx_look = look_angles(rx_ant[k], spec, rx_ref[k], rx_att, rx.mounting)
        g_tx_r[k] = tx.pattern.gain_dbi(tx_look.theta_rad, tx_look.phi_rad)
        g_rx_r[k] = rx.pattern.gain_dbi(rx_look.theta_rad, rx_look.phi_rad)
        ratio = np.power(10.0, (g_tx_r[k] + g_rx_r[k] - g_tx_direct[k] - g_rx_direct[k]) / 20.0)
        a = two_ray.two_ray_loss_db(
            geometry,
            frequency_hz,
            reflection.permittivity,
            reflection.conductivity_s_per_m,
            reflection.polarisation,
            ratio,
        )
        null[k] = ~np.isfinite(a)
        loss[k] = np.where(np.isfinite(a), a, np.nan)
        phase_error, hidden = two_ray.curvature_phase_error_rad(
            d[k], h1[k], h2[k], reflection.effective_radius_m, frequency_hz
        )
        flat_earth[k] = hidden | (phase_error > two_ray.FLAT_EARTH_PHASE_BOUND_RAD)
    reasons = {
        "two_ray_null": null,
        "two_ray_below_surface": below,
        "two_ray_polarisation_unsupported": np.full(n, circular),
    }
    return _GroundRay(loss, g_tx_r, g_rx_r, reasons, flat_earth)


@dataclass
class SlowTerms:
    """Slow-model terms of one link at the analysis step centres (decision 0011).

    ``excess_db`` is the slow models' loss over free space at T_k; it is added
    to the free-space loss of every fast sample in step k. NaN where it could
    not be computed.
    """

    loss_db: FloatArray
    excess_db: FloatArray
    model_free_space_loss_db: FloatArray
    atmospheric_absorption_db: FloatArray
    distance_m: FloatArray
    tx_height_m: FloatArray
    rx_height_m: FloatArray
    additive_loss_db: FloatArray
    clearance_m: FloatArray
    fresnel_radius_m: FloatArray
    bullington_distance_m: FloatArray
    bullington_nu: FloatArray
    mode: list[str | None]
    flags: list[set[str]]
    profiles: list[tuple[int, dict[str, npt.NDArray[np.generic]]]] = field(default_factory=list)
    """(index of the step in the chunk, columns of results.profiles) where a profile was used."""


def _profile_columns(
    profile: Profile, tx_height_m: float, rx_height_m: float, frequency_hz: float, radius_m: float
) -> dict[str, npt.NDArray[np.generic]]:
    """The stored columns of one raw profile, except the link and step (decision 0024)."""
    x, d = profile.distance_m, profile.length_m
    if d > 0:
        ray = ray_height_m(x, d, tx_height_m, rx_height_m)
        fresnel = first_fresnel_radius_m(frequency_hz, x, d - x)
    else:  # one antenna is straight above the other: there is no path to draw along
        ray, fresnel = np.full(x.size, np.nan), np.full(x.size, np.nan)
    return {
        "point": np.arange(x.size, dtype=np.int64),
        "distance_m": x,
        "lat_rad": profile.lat_rad,
        "lon_rad": profile.lon_rad,
        "terrain_m": profile.terrain_m,
        "height_m": profile.height_m,
        "bulge_m": earth_bulge_m(x, d, radius_m),
        "ray_height_m": ray,
        "fresnel_radius_m": fresnel,
        "building": profile.building.astype(np.int64),
    }


def _antennas_at(
    tx: End, rx: End, tx_track: Track, rx_track: Track
) -> tuple[npt.NDArray[np.intp], FloatArray, FloatArray]:
    """Indices with every input present, and the two phase centres there (ECEF)."""
    missing = (
        np.isnan(tx_track.ecef_m).any(axis=1)
        | np.isnan(tx_track.attitude_xyzw).any(axis=1)
        | np.isnan(rx_track.ecef_m).any(axis=1)
        | np.isnan(rx_track.attitude_xyzw).any(axis=1)
    )
    idx = np.flatnonzero(~missing)
    if idx.size == 0:
        empty = np.empty((0, 3))
        return idx, empty, empty
    tx_att = Attitude.from_quaternion_xyzw(tx_track.attitude_xyzw[idx])
    rx_att = Attitude.from_quaternion_xyzw(rx_track.attitude_xyzw[idx])
    tx_ant = antenna_position_ecef(tx_track.ecef_m[idx], tx_att, tx.antenna.lever_arm_body_m)
    rx_ant = antenna_position_ecef(rx_track.ecef_m[idx], rx_att, rx.antenna.lever_arm_body_m)
    return idx, tx_ant, rx_ant


def slow_terms(
    link: Link,
    models: list[Selected],
    tx: End,
    rx: End,
    tx_track: Track,
    rx_track: Track,
    analysis_t_s: FloatArray,
    geoid_grids: dict[str, Path],
    strict: bool,
    terrain: Terrain | None = None,
) -> SlowTerms | None:
    """Evaluate the slow models once per analysis step, at its centre (design doc 11.2 step 5).

    Each model gets the straight-line range, the WGS 84 geodesic distance
    between the antennas' ground points and the antenna heights in the
    reference it asks for (ellipsoidal, or above mean sea level through the
    selection's geoid grid). A model that needs a profile also gets the raw
    profile between the antennas' ground points (design doc 7.2), with the
    selection's geoid attached for an MSL model, or curved with k R1 for a
    model that does not handle curvature, and the effective Earth radius.
    Out-of-envelope calls are flagged with the model's identifier, or refused
    in strict mode. Returns None if the link has no slow model.
    """
    if not any(s.model.slow for s in models):
        return None
    n = analysis_t_s.size

    def nan() -> FloatArray:
        return np.full(n, np.nan)

    out = SlowTerms(
        nan(),
        nan(),
        nan(),
        nan(),
        nan(),
        nan(),
        nan(),
        nan(),
        nan(),
        nan(),
        nan(),
        nan(),
        [None] * n,
        [set() for _ in range(n)],
    )
    idx, tx_ant, rx_ant = _antennas_at(tx, rx, tx_track, rx_track)
    present = set(idx.tolist())
    for i in range(n):
        if i not in present:
            out.flags[i].add("model_inputs_missing")
    if idx.size == 0:
        return out
    range_m = np.linalg.norm(rx_ant - tx_ant, axis=1)
    fsl = p525.free_space_loss_db(range_m, link.frequency_hz)
    tx_lat, tx_lon, tx_h = ecef_to_geodetic(tx_ant)
    rx_lat, rx_lon, rx_h = ecef_to_geodetic(rx_ant)
    distance = geodesic_inverse(tx_lat, tx_lon, rx_lat, rx_lon).distance_m
    out.distance_m[idx] = distance

    grids: dict[str, GeoidGrid] = {}

    def geoid(datum: str) -> GeoidGrid:
        if datum not in grids:
            grids[datum] = GeoidGrid(geoid_grids[datum], datum)
        return grids[datum]

    def heights(selected: Selected) -> tuple[FloatArray, FloatArray]:
        if selected.model.height_reference == "ellipsoidal":
            return np.asarray(tx_h), np.asarray(rx_h)
        if selected.model.height_reference == "above_ground":
            # Above the profile's height at each end (DEM with buildings merged,
            # both ellipsoidal): ITM's structural heights (decision 0021). NaN
            # where an end has no terrain.
            equal = bool(getattr(selected.model, "equal_spacing", False))
            ends = np.array(
                [
                    (raw_profile(j, equal).height_m[0], raw_profile(j, equal).height_m[-1])
                    for j in range(idx.size)
                ],
                dtype=np.float64,
            ).reshape(-1, 2)
            return np.asarray(tx_h) - ends[:, 0], np.asarray(rx_h) - ends[:, 1]
        datum = selected.selection.msl_datum
        assert datum is not None  # the loader requires it for MSL models
        grid = geoid(datum)
        try:
            return (
                np.asarray(tx_h) - grid.undulation_m(tx_lat, tx_lon),
                np.asarray(rx_h) - grid.undulation_m(rx_lat, rx_lon),
            )
        except DatumError as exc:
            raise RunError(f"link {link.id!r}: {selected.model.id}: {exc}") from exc

    profiles: dict[tuple[int, bool], Profile] = {}

    def raw_profile(j: int, equal_spacing: bool = False) -> Profile:
        key = (j, equal_spacing)
        if key not in profiles:
            assert terrain is not None  # the loader requires a DEM for profile models
            try:
                profiles[key] = terrain.profile(
                    float(tx_lat[j]),
                    float(tx_lon[j]),
                    float(rx_lat[j]),
                    float(rx_lon[j]),
                    equal_spacing=equal_spacing,
                )
            except TerrainError as exc:
                raise RunError(f"link {link.id!r}, t = {analysis_t_s[idx[j]]} s: {exc}") from exc
        return profiles[key]

    def model_profile(selected: Selected, j: int) -> Profile | None:
        model = selected.model
        if not model.needs_profile:
            return None
        profile = raw_profile(j, bool(getattr(model, "equal_spacing", False)))
        if not model.handles_curvature:
            assert terrain is not None
            profile = replace(profile, height_m=profile.curved(terrain.effective_radius_m))
        # The geoid goes with every model that names an msl_datum: P.528 and P.526 take
        # heights above sea level; ITM takes its profile above sea level (decision 0021).
        if selected.selection.msl_datum is not None and profile.complete:
            datum = selected.selection.msl_datum
            assert datum is not None
            try:
                profile = profile.with_geoid(geoid(datum))
            except DatumError as exc:
                raise RunError(f"link {link.id!r}: {model.id}: {exc}") from exc
        return profile

    def path_inputs(selected: Selected, j: int, h_tx: FloatArray, h_rx: FloatArray) -> PathInputs:
        def value(key: str) -> object:
            return setting(selected, key)[0]

        def number(key: str) -> float | None:
            v = value(key)
            return None if v is None else float(v)  # type: ignore[arg-type]

        def text(key: str) -> str | None:
            v = value(key)
            return None if v is None else str(v)

        def flag(key: str) -> bool | None:
            v = value(key)
            return None if v is None else bool(v)

        return PathInputs(
            frequency_hz=link.frequency_hz,
            range_m=float(range_m[j]),
            distance_m=float(distance[j]),
            heights_m=(float(h_tx[j]), float(h_rx[j])),
            time_percent=_time_percent(selected),
            polarisation=text("polarisation"),
            ground_permittivity=number("ground_permittivity"),
            ground_conductivity_s_per_m=number("ground_conductivity"),
            profile=model_profile(selected, j),
            effective_radius_m=None if terrain is None else terrain.effective_radius_m,
            location_percent=number("location_percent"),
            situation_percent=number("situation_percent"),
            climate=text("climate"),
            surface_refractivity_n_units=number("surface_refractivity"),
            variability_mode=text("variability_mode"),
            eliminate_location_variability=flag("eliminate_location_variability"),
            eliminate_situation_variability=flag("eliminate_situation_variability"),
        )

    # Keep the raw profile the models use, for the run folder (decision 0024).
    for selected in models:
        if selected.model.needs_profile:
            assert terrain is not None
            equal = bool(getattr(selected.model, "equal_spacing", False))
            for j, k in enumerate(idx.tolist()):
                columns = _profile_columns(
                    raw_profile(j, equal),
                    float(tx_h[j]),
                    float(rx_h[j]),
                    link.frequency_hz,
                    terrain.effective_radius_m,
                )
                out.profiles.append((k, columns))
            break

    # An additive model may set the heights the primary model is given (decision 0019: P.526
    # gives P.528 the heights above the surface fitted to the profile).
    primary_heights: tuple[FloatArray, FloatArray] | None = None
    for selected in models[1:]:
        provider = getattr(selected.model, "primary_heights", None)
        if provider is None:
            continue
        p_tx, p_rx = heights(selected)
        given = [provider(path_inputs(selected, j, p_tx, p_rx)) for j in range(idx.size)]
        primary_heights = (
            np.array([g[0] for g in given], dtype=np.float64),
            np.array([g[1] for g in given], dtype=np.float64),
        )
        break

    total = np.array(fsl, dtype=np.float64)  # free space unless a slow primary replaces it
    additive = np.zeros(idx.size)
    for position, selected in enumerate(models):
        model = selected.model
        if not model.slow:
            continue
        h_tx, h_rx = heights(selected)
        if position == 0 and primary_heights is not None:
            h_tx, h_rx = primary_heights
        if position == 0:
            out.tx_height_m[idx], out.rx_height_m[idx] = h_tx, h_rx
        for j, k in enumerate(idx.tolist()):
            path = replace(
                path_inputs(selected, j, h_tx, h_rx),
                primary_mode=None if position == 0 else out.mode[k],
            )
            try:
                flags = check_envelope(model, path, strict)
            except OutOfEnvelopeError as exc:
                raise RunError(f"link {link.id!r}, t = {analysis_t_s[k]} s: {exc}") from exc
            result = model.evaluate(path)
            out.flags[k] |= {f"{model.id}_{f}" for f in flags | result.flags}
            if position == 0:
                total[j] = result.loss_db
                out.mode[k] = result.mode
                out.model_free_space_loss_db[k] = result.components_db.get(
                    "model_free_space_loss_db", np.nan
                )
                out.atmospheric_absorption_db[k] = result.components_db.get(
                    "atmospheric_absorption_db", np.nan
                )
            else:
                total[j] = total[j] + result.loss_db
                additive[j] = additive[j] + result.loss_db
            if "clearance_m" in result.diagnostics:
                out.clearance_m[k] = result.diagnostics["clearance_m"]
                out.fresnel_radius_m[k] = result.diagnostics["fresnel_radius_m"]
            if "bullington_nu" in result.diagnostics:
                out.bullington_nu[k] = result.diagnostics["bullington_nu"]
                out.bullington_distance_m[k] = result.diagnostics["bullington_distance_m"]
    out.loss_db[idx] = total
    out.excess_db[idx] = total - fsl
    if len(models) > 1:
        out.additive_loss_db[idx] = additive
    return out


TERRAIN_STEP_TOLERANCE_DB = 0.5
"""epsilon of decision 0011: the largest error allowed in a slow term within a step."""
MAX_STEP_PROBES = 5000
"""At most this many probe instants per link for the terrain step limit (decision 0019)."""


@dataclass(frozen=True)
class StepProbe:
    """The binding probe of the terrain analysis-step limit (decision 0011)."""

    link_id: str
    time_s: float
    step_s: float
    fresnel_radius_m: float
    obstacle_distance_m: float
    path_length_m: float
    height_rate_m_s: float
    terrain_slope: float
    clearance_fraction: float

    def describe(self) -> dict[str, object]:
        return {
            "link_id": self.link_id,
            "time_s": self.time_s,
            "limit_s": self.step_s,
            "fresnel_radius_m": self.fresnel_radius_m,
            "obstacle_distance_m": self.obstacle_distance_m,
            "path_length_m": self.path_length_m,
            "height_rate_m_s": self.height_rate_m_s,
            "terrain_slope": self.terrain_slope,
            "clearance_fraction": self.clearance_fraction,
        }


def _local_axes(lat: float, lon: float) -> tuple[FloatArray, FloatArray, FloatArray]:
    """North, east and up unit vectors in ECEF at a geodetic position (radians)."""
    sl, cl, so, co = math.sin(lat), math.cos(lat), math.sin(lon), math.cos(lon)
    north = np.array([-sl * co, -sl * so, cl])
    east = np.array([-so, co, 0.0])
    up = np.array([cl * co, cl * so, sl])
    return north, east, up


def terrain_step_limit(
    link: Link,
    tx: End,
    rx: End,
    tx_track: Track,
    rx_track: Track,
    times_s: FloatArray,
    terrain: Terrain,
) -> StepProbe | None:
    """The terrain limit on the analysis step for one link (decision 0011; decision 0019).

    At probe instants (the fast times, thinned evenly to at most
    MAX_STEP_PROBES), wherever the tool's own clearance test finds the worst
    obstacle below 0.6 F1 (diffraction can be non-zero there):

        dt <= 2 eps F1 / (sqrt(2) k_nu hdot),
        hdot = (d2 / d) m_tx + (d1 / d) m_rx,
        m = |v_up| + theta_el |v_along| + s |v_across|

    with eps = 0.5 dB and k the largest slope of the section 4.5 loss with nu:
    k = k_nu (1 + (10 + 0.02 d) / 6), k_nu = 20 / ln 10 dB per unit nu (eq. 30) and
    the factor from eq. 57 (d in km; decision 0019 corrects decision 0017, which
    took k_nu alone),
    F1 the first Fresnel radius at the obstacle, d1 and d2 its distances from
    the transmit and receive ends, v an antenna's velocity (central difference
    of its fast-rate positions), theta_el the ray's elevation at that end and s
    the DEM's slope at the obstacle. The motion of each end moves the ray at
    the obstacle by the fraction of the path from the other end. Returns the
    probe with the smallest limit, or None if no probe is near grazing.
    """
    from link_lyrebird.geometry.clearance import (
        OBSTRUCTED_FRACTION,
        clearance,
        first_fresnel_radius_m,
    )
    from link_lyrebird.geometry.geodesic import geodesic_direct
    from link_lyrebird.propagation.p526 import K_NU_DB

    idx, tx_ant, rx_ant = _antennas_at(tx, rx, tx_track, rx_track)
    m = times_s.size
    if idx.size == 0:
        return None
    full_tx = np.full((m, 3), np.nan)
    full_rx = np.full((m, 3), np.nan)
    full_tx[idx], full_rx[idx] = tx_ant, rx_ant

    def velocity(points: FloatArray, i: int) -> FloatArray | None:
        if i == 0 or i == m - 1:
            return None
        v = (points[i + 1] - points[i - 1]) / (times_s[i + 1] - times_s[i - 1])
        return None if np.any(np.isnan(v)) else v

    probes = idx
    if probes.size > MAX_STEP_PROBES:
        probes = probes[
            np.unique(np.rint(np.linspace(0, probes.size - 1, MAX_STEP_PROBES))).astype(np.intp)
        ]
    ae = terrain.effective_radius_m
    best: StepProbe | None = None
    for i in probes.tolist():
        v_tx, v_rx = velocity(full_tx, i), velocity(full_rx, i)
        if v_tx is None or v_rx is None:
            continue
        p_tx, p_rx = full_tx[i], full_rx[i]
        lat_t, lon_t, h_t = (float(x) for x in ecef_to_geodetic(p_tx))
        lat_r, lon_r, h_r = (float(x) for x in ecef_to_geodetic(p_rx))
        try:
            profile = terrain.profile(lat_t, lon_t, lat_r, lon_r)
        except TerrainError:
            continue
        if not profile.complete:
            continue
        clear = clearance(profile.distance_m, profile.height_m, h_t, h_r, link.frequency_hz, ae)
        if not clear.worst_fraction < OBSTRUCTED_FRACTION:
            continue
        d = profile.length_m
        d1 = clear.worst_distance_m
        d2 = d - d1
        f1 = float(first_fresnel_radius_m(link.frequency_hz, d1, d2))
        inverse = geodesic_inverse(lat_t, lon_t, lat_r, lon_r)
        az = {"tx": float(inverse.azimuth1_rad), "rx": float(inverse.azimuth2_rad)}
        # DEM slope at the obstacle: central differences one native spacing north-south and
        # east-west, along geodesics.
        j = int(np.argmin(np.abs(profile.distance_m - d1)))
        lat_o, lon_o = float(profile.lat_rad[j]), float(profile.lon_rad[j])
        step = terrain.dem.spacing_m(lat_o)
        bearings = np.array([0.0, math.pi, math.pi / 2, -math.pi / 2])
        lats, lons, _ = geodesic_direct(
            np.full(4, lat_o), np.full(4, lon_o), bearings, np.full(4, step)
        )
        hn, hs, he, hw = (float(x) for x in terrain.dem.ellipsoidal_height_m(lats, lons))
        slope = math.hypot((hn - hs) / (2 * step), (he - hw) / (2 * step))
        if math.isnan(slope):
            continue
        rates = {}
        for name, pos, other, vel, lat, lon in (
            ("tx", p_tx, p_rx, v_tx, lat_t, lon_t),
            ("rx", p_rx, p_tx, v_rx, lat_r, lon_r),
        ):
            north, east, up = _local_axes(lat, lon)
            along = math.cos(az[name]) * north + math.sin(az[name]) * east
            across = -math.sin(az[name]) * north + math.cos(az[name]) * east
            ray = other - pos
            elevation = abs(math.asin(float(np.dot(ray, up)) / float(np.linalg.norm(ray))))
            rates[name] = (
                abs(float(np.dot(vel, up)))
                + elevation * abs(float(np.dot(vel, along)))
                + slope * abs(float(np.dot(vel, across)))
            )
        hdot = (d2 / d) * rates["tx"] + (d1 / d) * rates["rx"]
        if not hdot > 0:
            continue
        # Slope of the loss the composite uses: P.526-16 eq. 57 gives dL_b/dL_uc =
        # 1 + exp(-L_uc / 6)(10 + 0.02 d) / 6 <= 1 + (10 + 0.02 d) / 6 (d in km), and
        # dL_uc/dnu <= 20 / ln 10 (eq. 31's largest slope, at nu = 0.1; eq. 30's at 0).
        k_loss = K_NU_DB * (1.0 + (10.0 + 0.02 * d / 1000.0) / 6.0)
        limit = 2.0 * TERRAIN_STEP_TOLERANCE_DB * f1 / (math.sqrt(2.0) * k_loss * hdot)
        if best is None or limit < best.step_s:
            best = StepProbe(
                link.id, float(times_s[i]), limit, f1, d1, d, hdot, slope, clear.worst_fraction
            )
    return best


DEFAULT_TIME_PERCENT = 50.0
"""Design doc 6.3: "A run uses one stated percentage per link (median by default)"."""


def setting(selected: Selected, key: str) -> tuple[object, str | None]:
    """A selection key's value and, if the model's default was used, that default's source.

    The scenario's value when given; else the model's declared default
    (decision 0021); else None. Keys the model does not accept are None.
    """
    if key not in selected.model.parameters.accepted:
        return None, None
    given = getattr(selected.selection, SELECTION_KEYS[key])
    if given is not None:
        return given, None
    defaults: dict[str, Default] = getattr(selected.model, "defaults", {})
    if key in defaults:
        return defaults[key].value, defaults[key].source
    return None, None


def _time_percent(selected: Selected) -> float | None:
    """The time percentage a model is run at: the scenario's, or the median by default."""
    if "time_percent" not in selected.model.parameters.accepted:
        return None
    given = selected.selection.time_percent
    return DEFAULT_TIME_PERCENT if given is None else given


def apply_slow_terms(
    terms: FastTerms, slow: SlowTerms, lo: npt.NDArray[np.intp], hi: npt.NDArray[np.intp]
) -> None:
    """Add each step's excess over free space to its fast samples (decision 0011).

    L_b(t) = L_fs(t) + [L_model(T_k) - L_fs(T_k)] for every fast sample t in
    step k's window. A missing excess makes those samples missing.
    """
    excess = np.full(terms.rx_power_dbm.shape, np.nan)
    for k in range(lo.size):
        excess[lo[k] : hi[k]] = slow.excess_db[k]
    present = ~np.isnan(terms.rx_power_dbm)
    terms.basic_loss_db = terms.basic_loss_db + excess
    terms.rx_power_dbm = terms.rx_power_dbm - excess
    terms.reasons["model_not_computed"] = present & np.isnan(excess)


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
    # Stage 9 (decision 0021): the two-ray term and the gains along the reflected ray.
    ("ground_reflection_loss", "db", "ground_reflection_loss_db"),
    ("tx_reflection_gain", "dbi", "tx_reflection_gain_dbi"),
    ("rx_reflection_gain", "dbi", "rx_reflection_gain_dbi"),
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
    slow: SlowTerms | None = None,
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
    count = hi - lo

    def steps_with(mask: BoolArray) -> BoolArray:
        """Steps with a True sample in their window."""
        total = np.concatenate([[0], np.cumsum(mask)])
        return np.asarray(total[hi] > total[lo])

    def add_flag(name: str, steps: BoolArray) -> None:
        for i in np.flatnonzero(steps):
            flags[i].add(name)

    missing = steps_with(np.isnan(p))
    add_flag("empty_window", count == 0)
    for name, mask in terms.notes.items():
        add_flag(name, steps_with(mask))
    for name, mask in terms.reasons.items():
        add_flag(name, missing & steps_with(mask))
    # Mean in linear watts (design doc 3.1: dB values are never averaged).
    p_w = np.power(10.0, p / 10.0) * 1e-3
    for i in np.flatnonzero((count > 0) & ~missing).tolist():
        first, last = int(lo[i]), int(hi[i])
        if last - first == 1:
            at_min[i] = at_max[i] = first
            total_w = float(p_w[first])
        else:
            window = p[first:last]
            at_min[i] = first + int(np.argmin(window))
            at_max[i] = first + int(np.argmax(window))
            total_w = math.fsum(p_w[first:last])
        mean_dbm[i] = (
            10.0 * math.log10(total_w / (last - first) / 1e-3) if total_w > 0 else -math.inf
        )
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
        "samples": count.astype(np.int64),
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
    # Slow-model terms at the step centre (null when the link has no slow model).
    for name, attr in _SLOW_COLUMNS:
        values[name] = const(None) if slow is None else getattr(slow, attr).copy()
    modes = np.array([None] * n if slow is None else slow.mode, dtype=object)
    values["propagation_mode"] = modes
    if slow is not None:
        for i in range(n):
            flags[i] |= slow.flags[i]
    for label, where in (("min", at_min), ("max", at_max)):
        values[f"time_at_{label}_s"] = pick(fast_t, where)
        for stem, unit, attr in _SAMPLE_TERMS:
            values[f"{stem}_at_{label}_{unit}"] = pick(getattr(terms, attr), where)
    # One tuple per distinct set of flags: most rows share a few.
    shared: dict[frozenset[str], tuple[str, ...]] = {}
    flag_rows = []
    for row in flags:
        key = frozenset(row)
        if key not in shared:
            shared[key] = tuple(sorted(constant_flags | key))
        flag_rows.append(shared[key])
    return LinkRows(values, tuple(flag_rows))


# Slow-model columns, as (column, SlowTerms field).
_SLOW_COLUMNS = (
    ("model_loss_db", "loss_db"),
    ("model_excess_db", "excess_db"),
    ("model_free_space_loss_db", "model_free_space_loss_db"),
    ("atmospheric_absorption_db", "atmospheric_absorption_db"),
    ("model_distance_m", "distance_m"),
    ("model_tx_height_m", "tx_height_m"),
    ("model_rx_height_m", "rx_height_m"),
    ("additive_loss_db", "additive_loss_db"),
    ("clearance_m", "clearance_m"),
    ("fresnel_radius_m", "fresnel_radius_m"),
    ("bullington_distance_m", "bullington_distance_m"),
    ("bullington_nu", "bullington_nu"),
)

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
    "model_loss_db": "slow models' basic transmission loss at the step centre T_k",
    "model_excess_db": "slow models' loss over free space at T_k, added to every fast sample "
    "of the step (decision 0011)",
    "model_free_space_loss_db": "the primary model's own free-space loss at T_k",
    "atmospheric_absorption_db": "the primary model's atmospheric absorption at T_k",
    "model_distance_m": "WGS 84 geodesic distance between the antennas' ground points at T_k",
    "model_tx_height_m": "transmit antenna height given to the primary model at T_k: in its "
    "height reference, or above the profile's fitted surface with P.526 (decision 0019)",
    "model_rx_height_m": "receive antenna height given to the primary model at T_k: in its "
    "height reference, or above the profile's fitted surface with P.526 (decision 0019)",
    "additive_loss_db": "sum of the additive models' losses at T_k (included in model_loss_db); "
    "for P.526 the terrain excess over a smooth sea-level Earth (decision 0017)",
    "clearance_m": "clearance of the direct ray over the worst obstacle at T_k (k-factor "
    "Earth; design doc 7.3); negative when the ray is blocked",
    "fresnel_radius_m": "first Fresnel radius at the worst obstacle at T_k; clearance below "
    "0.6 of it is obstructed (design doc 7.3)",
    "bullington_distance_m": "distance from the transmitter to the Bullington point at T_k, or to "
    "the point of largest nu when the path is not trans-horizon (P.526-16 section 4.5.1)",
    "bullington_nu": "the nu of that point: nu_b (eq. 55), or nu_max (eq. 51)",
    "propagation_mode": "the primary model's propagation mode at T_k",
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
    *(name for name, _ in _SLOW_COLUMNS),
    "propagation_mode",
]
for _label in ("min", "max"):
    _ORDER.append(f"time_at_{_label}_s")
    _ORDER += [f"{stem}_at_{_label}_{unit}" for stem, unit, _ in _SAMPLE_TERMS]
_ORDER.append("flags")
RESULT_COLUMNS: tuple[str, ...] = tuple(_ORDER)


def _results_table(links: list[tuple[str, list[LinkRows]]]) -> ResultsTable:
    """One table from every link's chunks, in link order then step order.

    Takes each chunk's columns out as it stacks them, so the rows are not held
    twice (a 4-hour run at 100 Hz can have millions).
    """
    columns: list[Column] = []
    for name in RESULT_COLUMNS:
        doc = _COLUMN_DOCS[name]
        if name == "flags":
            flags = tuple(row for _, parts in links for part in parts for row in part.flags)
            columns.append(Column(name, Kind.FLAGS, flags, doc))
            continue
        if name == "link_id":
            ids = [np.full(len(p.flags), lid, dtype=object) for lid, parts in links for p in parts]
            columns.append(Column(name, Kind.STRING, np.concatenate(ids), doc))
            continue
        values = np.concatenate([part.values.pop(name) for _, parts in links for part in parts])
        kind = (
            Kind.STRING
            if name == "propagation_mode"
            else Kind.INT64
            if name in ("step", "samples")
            else Kind.FLOAT64
        )
        columns.append(Column(name, kind, values, doc))
    return ResultsTable(tuple(columns))


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------


def _model_flag_texts(flags: set[str]) -> dict[str, str]:
    """Descriptions of the model flags that occurred, for the manifest."""
    texts = {
        "out_of_envelope_frequency": "frequency outside the model's validity envelope",
        "out_of_envelope_height": "an antenna height outside the model's validity envelope",
        "out_of_envelope_distance": "distance outside the model's validity envelope",
        "out_of_envelope_time_percent": "time percentage outside the model's validity envelope",
        "p528_not_computed": "the P.528 reference implementation refused the inputs",
        "p528_missing_input": "a P.528 input was missing",
        "p528_warning_diffraction_troposcatter": "P.528 warning: the diffraction and "
        "troposcatter models may not be consistent (WARNING__DFRAC_TROPO_REGION)",
        "p528_warning_height_limit": "P.528 warning: a terminal is above the 20 km limit of the "
        "Recommendation; informative only (WARNING__HEIGHT_LIMIT_H_1/2)",
        "composite": "composite method: P.528 with heights above the profile's fitted surface, "
        "plus the P.526-16 section 4.5 terrain excess over that surface; not a standard model "
        "(decisions 0017, 0019)",
        "terrain_missing": "the profile crosses DEM nodata or leaves DEM coverage; no result "
        "(design doc 7.1)",
        "obstructed": "clearance below 0.6 of the first Fresnel radius at the worst obstacle "
        "(design doc 7.3)",
        "diffraction_angle_large": "the diffraction angle exceeds about 0.2 rad, outside the "
        "knife-edge assumption of P.526-16 section 4.1 (decision 0017)",
        "terrain_not_applied_troposcatter": "the path is obstructed but P.528 is in "
        "troposcatter mode, so no terrain excess was added (decision 0019)",
        **itm.FLAG_TEXTS,
        **two_ray.FLAG_TEXTS,
    }
    out: dict[str, str] = {}
    for flag in flags:
        if flag == "model_inputs_missing":
            out[flag] = "an antenna position or attitude is missing at the step centre"
            continue
        model_id, _, rest = flag.partition("_out_of_envelope_")
        if rest:
            out[flag] = f"{model_id}: {texts['out_of_envelope_' + rest]}"
            continue
        for key, text in texts.items():
            if flag.endswith(key):
                out[flag] = f"{flag[: -len(key) - 1]}: {text}"
                break
        else:
            out[flag] = flag
    return out


@dataclass(frozen=True)
class RunOutput:
    table: ResultsTable
    manifest: dict[str, object]
    """Everything except the run time and the results file hash, added when stored."""
    run_id: str
    tracks: ResultsTable
    """Each moving platform's position and attitude at every step centre (decision 0023)."""
    measured: ResultsTable | None
    """Measured values per step of the links that declare them, if any do (decision 0023)."""
    profiles: ProfileSpool | None = None
    """Path profiles waiting to be moved into the run folder (decision 0024)."""
    patterns: ResultsTable | None = None
    """Antenna gains on a display grid (decision 0025)."""
    buildings: ResultsTable | None = None
    """Building footprints, if the run's terrain has any (decision 0025)."""


def _tracks_table(
    scenario: Scenario, logs: dict[str, Trajectory], lines: Timelines
) -> ResultsTable:
    """Moving platforms at the step centres; a gap is null (design doc 13.1; decision 0023)."""
    parts: list[ResultsTable] = []
    t = lines.analysis_t_s
    for pid in sorted(logs):
        track = _track(scenario, _platform(scenario, pid), logs, lines, t)
        lat, lon, height = ecef_to_geodetic(track.ecef_m)
        columns = [
            Column("platform_id", Kind.STRING, np.full(t.size, pid, dtype=object), "platform"),
            Column(
                "step",
                Kind.INT64,
                np.rint(t / lines.analysis_step_s).astype(np.int64),
                "analysis step index k",
            ),
            Column("time_s", Kind.FLOAT64, t, "step centre T_k, seconds from the scenario epoch"),
            Column("lat_rad", Kind.FLOAT64, lat, "WGS 84 latitude of the reference point"),
            Column("lon_rad", Kind.FLOAT64, lon, "WGS 84 longitude of the reference point"),
            Column("height_m", Kind.FLOAT64, height, "height above the WGS 84 ellipsoid"),
        ]
        columns += [
            Column(
                f"body_to_ned_q{axis}",
                Kind.FLOAT64,
                track.attitude_xyzw[:, i].copy(),
                f"{axis} of the unit quaternion from body axes to local NED (Hamilton)",
            )
            for i, axis in enumerate("xyzw")
        ]
        parts.append(ResultsTable(tuple(columns)))
    return ResultsTable.concat(parts)


def _measured_table(
    scenario: Scenario, series: dict[str, MeasuredSeries], lines: Timelines
) -> ResultsTable | None:
    """Measured values on the analysis steps, one row per measured link per step."""
    parts: list[ResultsTable] = []
    t = lines.analysis_t_s
    for link in scenario.document.links:
        if link.id not in series:
            continue
        one = series[link.id]
        steps = aggregate_measured(one, t, lines.analysis_step_s)
        columns = [
            Column("link_id", Kind.STRING, np.full(t.size, link.id, dtype=object), "link"),
            Column(
                "step",
                Kind.INT64,
                np.rint(t / lines.analysis_step_s).astype(np.int64),
                "analysis step index k",
            ),
            Column(
                "measured_samples",
                Kind.INT64,
                steps.samples,
                "measured samples with a value in the step's window",
            ),
        ]
        for quantity, unit in (("rx_power", "dbm"), ("snr", "db")):
            for stat, values in (("min", steps.low), ("mean", steps.mean), ("max", steps.high)):
                columns.append(
                    Column(
                        f"measured_{quantity}_{stat}_{unit}",
                        Kind.FLOAT64,
                        values if quantity == one.quantity else np.full(t.size, np.nan),
                        f"{stat} of the measured {quantity} in the window"
                        + (", averaged in linear units" if stat == "mean" else ""),
                    )
                )
        parts.append(ResultsTable(tuple(columns)))
    return ResultsTable.concat(parts) if parts else None


def _platform_record(
    scenario: Scenario, pid: str, logs: dict[str, Trajectory], lines: Timelines
) -> dict[str, object]:
    """A platform in the manifest: provenance, antennas and, if it is fixed, where it is."""
    platform = _platform(scenario, pid)
    record: dict[str, object] = {
        "id": pid,
        "kind": "log" if pid in logs else "fixed",
        "provenance": logs[pid].provenance if pid in logs else None,
        "antennas": [
            {
                "id": a.id,
                "lever_arm_body_m": list(a.lever_arm_body_m),
                "mounting_ypr_rad": list(a.mounting_ypr_rad),
            }
            for a in platform.antennas
        ],
    }
    if pid not in logs:
        track = _track(scenario, platform, logs, lines, np.zeros(1))
        lat, lon, height = ecef_to_geodetic(track.ecef_m[0])
        record["position"] = {
            "lat_rad": float(lat),
            "lon_rad": float(lon),
            "height_m": float(height),
            "body_to_ned_xyzw": [float(q) for q in track.attitude_xyzw[0]],
        }
    return record


def software_versions() -> dict[str, str]:
    """Versions that determine the results (design doc 13.1). Module attributes, not
    package metadata, so the frozen executable reports the same values."""
    import numpy
    import pydantic
    import pyproj
    import scipy

    versions = {
        "link-lyrebird": __version__,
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


def _defaulted_keys(selected: Selected) -> dict[str, object]:
    """For a model that declares defaults (decision 0021): every such key's value, and the
    source of each default used. Empty for other models, so their records are unchanged."""
    defaults: dict[str, Default] = getattr(selected.model, "defaults", {})
    if not defaults:
        # Other keys the model takes (P.526 and two-ray ground constants, the two-ray
        # surface height), as given in the scenario.
        listed = {"time_percent", "polarisation", "msl_datum"}
        return {
            SELECTION_KEYS[key]: getattr(selected.selection, SELECTION_KEYS[key])
            for key in sorted(selected.model.parameters.accepted - listed)
        }
    out: dict[str, object] = {
        key: setting(selected, key)[0] for key in sorted(defaults) if key != "polarisation"
    }
    out["defaults_used"] = {
        key: source for key in sorted(defaults) if (source := setting(selected, key)[1]) is not None
    }
    return out


def _selection_record(selected: Selected) -> dict[str, object]:
    model, selection = selected.model, selected.selection
    takes_percent = "time_percent" in model.parameters.accepted
    return {
        "model": model.id,
        "standard": model.standard,
        "implementation": model.implementation,
        "time_percent": _time_percent(selected),
        "time_percent_source": None
        if not takes_percent
        else "scenario"
        if selection.time_percent is not None
        else "default: the median (design doc 6.3)",
        "polarisation": setting(selected, "polarisation")[0],
        "msl_datum": selection.msl_datum,
        **_defaulted_keys(selected),
        "height_reference": model.height_reference,
        "envelope_source": model.envelope.source,
        "rate": "slow: once per analysis step at its centre, applied as the excess over "
        "free space (decision 0011)"
        if model.slow
        else "fast (decision 0011)",
    }


# --------------------------------------------------------------------------
# Tasks: what one process computes at a time (design doc 11.3; decision 0022)
# --------------------------------------------------------------------------

CHUNK_FAST_SAMPLES = 50_000
"""Most fast samples in a chunk (unless one step alone has more)."""
CHUNK_SLOW_STEPS = 128
"""Most analysis steps in a chunk when a link has a slow model (tens of ms per step)."""


@dataclass(frozen=True)
class RunContext:
    """What every process needs once: the scenario and its loaded patterns."""

    scenario: Scenario
    patterns: dict[str, GainPattern]
    strict: bool


class RunState:
    """One process's view of a run: the context, with the terrain opened when first used."""

    def __init__(self, context: RunContext) -> None:
        self.context = context
        self._terrain: Terrain | None = None

    def link(self, link_id: str) -> tuple[Link, End, End]:
        scenario, patterns = self.context.scenario, self.context.patterns
        link = next(lk for lk in scenario.document.links if lk.id == link_id)
        return link, _end(scenario, link.tx, patterns), _end(scenario, link.rx, patterns)

    def terrain(self) -> Terrain:
        if self._terrain is None:
            environment = self.context.scenario.document.environment
            try:
                self._terrain = open_terrain(environment, environment.geoid_grids)
            except TerrainError as exc:
                raise RunError(f"environment: {exc}") from exc
            assert self._terrain is not None  # the loader requires a DEM for profile models
        return self._terrain


@dataclass(frozen=True)
class ProbeTask:
    """Find one link's terrain limit on the analysis step."""

    link_id: str
    tx_track: Track
    rx_track: Track
    times_s: FloatArray


def probe_link(state: RunState, task: ProbeTask) -> StepProbe | None:
    link, tx, rx = state.link(task.link_id)
    return terrain_step_limit(
        link, tx, rx, task.tx_track, task.rx_track, task.times_s, state.terrain()
    )


@dataclass(frozen=True)
class ChunkTask:
    """Compute one link over one run of consecutive analysis steps."""

    link_id: str
    timelines: Timelines
    """The run's timelines, cut to the chunk's steps and their fast samples."""
    tx_track: Track
    rx_track: Track
    slow_tracks: tuple[Track, Track] | None
    """Transmit and receive tracks at the step centres, if the link has a slow model."""
    assumed_from_gps_ns: int | None
    """Rows at or after this instant rest on the leap-second assumption (decision 0010)."""
    keep_profiles: bool = False
    """Return the link's path profiles as well (decision 0024)."""


@dataclass(frozen=True)
class ChunkResult:
    rows: LinkRows
    model_flags: frozenset[str]
    """Model flags that occurred, for the manifest's explanations."""
    profiles: ProfileRows | None = None


def compute_chunk(state: RunState, task: ChunkTask) -> ChunkResult:
    """Fast terms, slow terms and aggregation of one chunk (design doc 11.2 steps 3 to 6)."""
    environment = state.context.scenario.document.environment
    geoid_grids = dict(environment.geoid_grids)
    link, tx, rx = state.link(task.link_id)
    radios = _radios(link, tx, rx)
    chosen = _models(link)
    timelines = task.timelines
    terms = fast_terms(
        tx,
        rx,
        task.tx_track,
        task.rx_track,
        link.frequency_hz,
        radios,
        _reflection(chosen, geoid_grids, environment.k_factor),
    )
    constant = frozenset(
        {f"tx_{f.value}" for f in tx.pattern.flags(link.frequency_hz)}
        | {f"rx_{f.value}" for f in rx.pattern.flags(link.frequency_hz)}
    )
    model_flags: set[str] = set()
    slow = None
    profiles = None
    if task.slow_tracks is not None:
        slow = slow_terms(
            link,
            chosen,
            tx,
            rx,
            *task.slow_tracks,
            timelines.analysis_t_s,
            geoid_grids,
            state.context.strict,
            state.terrain() if any(s.model.needs_profile for s in chosen) else None,
        )
        assert slow is not None
        lo, hi = window_bounds(
            timelines.fast_t_s, timelines.analysis_t_s, timelines.analysis_step_s
        )
        apply_slow_terms(terms, slow, lo, hi)
        model_flags.update(*slow.flags)
        if task.keep_profiles:
            steps = np.rint(timelines.analysis_t_s / timelines.analysis_step_s).astype(np.int64)
            profiles = ProfileRows.join(
                link.id,
                [
                    {"step": np.full(len(columns["point"]), steps[k]), **columns}
                    for k, columns in slow.profiles
                ],
            )

    def row_flags(analysis_t: FloatArray) -> list[set[str]]:
        rows: list[set[str]] = [set() for _ in range(analysis_t.size)]
        if task.assumed_from_gps_ns is not None:
            instants = timelines.epoch_gps_ns + np.rint(analysis_t * 1e9).astype(np.int64)
            for i in np.flatnonzero(instants >= task.assumed_from_gps_ns):
                rows[i].add("leap_second_assumed")
        return rows

    rows = aggregate_link(terms, radios, timelines, constant, row_flags, slow)
    for row in set(rows.flags):
        model_flags |= {f for f in row if f.startswith("two_ray_")}
    return ChunkResult(rows, frozenset(model_flags), profiles)


def chunk_bounds(timelines: Timelines, slow: bool) -> list[tuple[int, int]]:
    """Analysis-step ranges [first, last) of a run's chunks.

    They depend on the timelines and on whether any link has a slow model, and
    never on the number of processes: that is what makes serial and parallel
    runs the same computation (decision 0022).
    """
    per_step = max(1, math.ceil(timelines.analysis_step_s / timelines.fast_step_s))
    size = max(1, CHUNK_FAST_SAMPLES // per_step)
    if slow:
        size = min(size, CHUNK_SLOW_STEPS)
    n = timelines.analysis_t_s.size
    return [(first, min(first + size, n)) for first in range(0, n, size)]


def _terrain_default_step(
    runner: TaskRunner[RunContext, RunState],
    scenario: Scenario,
    fast: FastStep,
    epoch_gps_ns: int,
    logs: dict[str, Trajectory],
    on_links: list[str],
    terrain_links: list[str],
) -> tuple[tuple[float, str], StepProbe | None]:
    """The default analysis step with terrain (decision 0011; decision 0019).

    The smallest terrain limit over every terrain link's probes, rounded down to
    a whole number of fast steps and never finer than the fast step. With no
    probe near grazing there is no bound, and the fast step is used.
    """
    probe_lines = _timelines(scenario, fast, epoch_gps_ns, (fast.step_s, "probe"))
    probe_tracks = {
        pid: _track(scenario, _platform(scenario, pid), logs, probe_lines) for pid in on_links
    }
    tasks = [
        ProbeTask(
            link.id,
            probe_tracks[link.tx.split("/")[0]],
            probe_tracks[link.rx.split("/")[0]],
            probe_lines.fast_t_s,
        )
        for link in scenario.document.links
        if link.id in terrain_links
    ]
    best: StepProbe | None = None
    for probe in runner.run(probe_link, tasks):
        if probe is not None and (best is None or probe.step_s < best.step_s):
            best = probe
    if best is None:
        return (
            fast.step_s,
            "default: the fast step; no terrain probe was near grazing, so the terrain limit "
            "sets no bound (decisions 0011, 0019)",
        ), None
    whole = max(1, math.floor(best.step_s / fast.step_s))
    return (
        whole * fast.step_s,
        "default: the terrain limit 2 eps F1 / (sqrt(2) k hdot), eps = 0.5 dB, k = k_nu (1 + "
        "(10 + 0.02 d) / 6), rounded down to whole fast steps (decisions 0011, 0019)",
    ), best


def _chunk_tasks(
    scenario: Scenario,
    timelines: Timelines,
    logs: dict[str, Trajectory],
    on_links: list[str],
    slow_links: list[str],
    assumed_from_gps_ns: int | None,
    keep_profiles: bool,
) -> list[ChunkTask]:
    """Every chunk of every link, by chunk and then by link.

    In that order a process that computes two links between the same antennas
    finds the second one's profiles in its cache.
    """

    def tracks_at(times_s: FloatArray) -> dict[str, Track]:
        return {
            pid: _track(scenario, _platform(scenario, pid), logs, timelines, times_s)
            for pid in on_links
        }

    def cut(track: Track, first: int, last: int) -> Track:
        return Track(track.platform_id, track.ecef_m[first:last], track.attitude_xyzw[first:last])

    tracks = tracks_at(timelines.fast_t_s)
    slow_tracks = tracks_at(timelines.analysis_t_s) if slow_links else {}
    lo, hi = window_bounds(timelines.fast_t_s, timelines.analysis_t_s, timelines.analysis_step_s)
    tasks: list[ChunkTask] = []
    for first, last in chunk_bounds(timelines, bool(slow_links)):
        a, b = int(lo[first]), int(hi[last - 1])
        part = replace(
            timelines,
            fast_t_s=timelines.fast_t_s[a:b],
            analysis_t_s=timelines.analysis_t_s[first:last],
        )
        for link in scenario.document.links:
            tx_id, rx_id = link.tx.split("/")[0], link.rx.split("/")[0]
            slow = None
            if link.id in slow_links:
                slow = (
                    cut(slow_tracks[tx_id], first, last),
                    cut(slow_tracks[rx_id], first, last),
                )
            tasks.append(
                ChunkTask(
                    link.id,
                    part,
                    cut(tracks[tx_id], a, b),
                    cut(tracks[rx_id], a, b),
                    slow,
                    assumed_from_gps_ns,
                    keep_profiles and slow is not None,
                )
            )
    return tasks


MIN_FAST_TASKS = 32
"""Fewest tasks for which a run with no slow model starts worker processes by itself.

Such a task takes about 0.1 to 0.2 s, so fewer would cost about as much to hand
out as to compute. It affects speed only, never results (decision 0022)."""


def automatic_jobs(tasks: int, slow: bool) -> int:
    """Processes to use when the caller leaves it open: all, unless the work is small."""
    return default_jobs() if slow or tasks >= MIN_FAST_TASKS else 1


def compute_run(
    scenario: Scenario,
    *,
    strict: bool = False,
    jobs: int | None = 1,
    profile_spool: Path | None = None,
) -> RunOutput:
    """Compute every link of a scenario (see the module docstring).

    ``strict``: refuse any model call outside its validity envelope instead
    of flagging it (design doc 10.2; the default for automated test runs).

    ``jobs``: how many processes to use, or None to choose by the amount of work
    (:func:`automatic_jobs`). The results do not depend on it. Unless it is 1, a
    script that calls this must guard its entry point with
    ``if __name__ == "__main__":``, as Python's multiprocessing requires.

    ``profile_spool``: a file to create for the path profiles of links that use
    terrain, on the volume of the run folder to be (it can be large). Give
    ``RunOutput.profiles`` to ``write_run``, which moves it. None stores none. It
    is removed if the run fails.
    """
    uses_terrain = any(s.model.needs_profile for lk in scenario.document.links for s in _models(lk))
    if profile_spool is None or not uses_terrain:
        return _compute_run(scenario, strict, jobs, None)
    with ProfileSpool(profile_spool) as spool:
        return _compute_run(scenario, strict, jobs, spool)


def _compute_run(
    scenario: Scenario, strict: bool, jobs: int | None, spool: ProfileSpool | None
) -> RunOutput:
    doc = scenario.document
    link_models = {link.id: _models(link) for link in doc.links}
    slow_links = [lid for lid, chosen in link_models.items() if any(s.model.slow for s in chosen)]
    terrain_links = [
        lid for lid, chosen in link_models.items() if any(s.model.needs_profile for s in chosen)
    ]
    untimed = [lid for lid in slow_links if lid not in terrain_links]
    if untimed and doc.scenario.analysis_step_s is None:
        raise RunError(
            f"link {untimed[0]!r} uses a slow model without terrain, which needs "
            "scenario.analysis_step: the error-budget default covers only terrain diffraction "
            "(decisions 0011, 0019)"
        )
    terrain: Terrain | None = None
    if terrain_links:
        try:
            terrain = open_terrain(doc.environment, doc.environment.geoid_grids)
        except TerrainError as exc:
            raise RunError(f"environment: {exc}") from exc
    try:
        table = scenario_leap_seconds(scenario)
        epoch_gps_ns = datetime_to_gps_ns(doc.scenario.epoch_utc, table)
    except LeapSecondError as exc:
        raise RunError(f"scenario.leap_seconds / epoch_utc: {exc}") from exc
    on_links = sorted({ref.split("/")[0] for link in doc.links for ref in (link.tx, link.rx)})
    logs = _ingest(scenario, on_links, table, epoch_gps_ns)
    measured: dict[str, MeasuredSeries] = {}
    for link in doc.links:
        if link.measured is not None:
            try:
                measured[link.id] = read_measured(
                    link.measured, epoch_gps_ns=epoch_gps_ns, leap_seconds=table
                )
            except IngestError as exc:
                raise RunError(f"link {link.id!r}: measured data: {exc}") from exc
    fast = _fast_step(scenario, logs)
    patterns: dict[str, GainPattern] = {}
    for link in doc.links:
        for ref in (link.tx, link.rx):
            _end(scenario, ref, patterns)  # loads the pattern
    default_analysis: tuple[float, str] | None = None
    binding: StepProbe | None = None
    model_flags: set[str] = set()
    expiry_ns = table.expiry_gps_ns()
    assumption_used = table.assume_none_after_expiry and (
        epoch_gps_ns >= expiry_ns
        or any(bool(t.provenance.get("leap_second_assumption_used")) for t in logs.values())
        or any(
            link.measured is not None
            and link.measured.time_base != "GPS"
            and table.assumed_after(measured[link.id].last_gps_ns)
            for link in doc.links
        )
    )
    parts: dict[str, list[LinkRows]] = {link.id: [] for link in doc.links}
    try:
        context = RunContext(scenario, patterns, strict)
        most = default_jobs() if jobs is None else jobs
        with TaskRunner(RunState, context, most) as runner:
            if terrain is not None and doc.scenario.analysis_step_s is None:
                default_analysis, binding = _terrain_default_step(
                    runner, scenario, fast, epoch_gps_ns, logs, on_links, terrain_links
                )
            timelines = _timelines(scenario, fast, epoch_gps_ns, default_analysis)
            tasks = _chunk_tasks(
                scenario,
                timelines,
                logs,
                on_links,
                slow_links,
                expiry_ns if assumption_used else None,
                spool is not None,
            )
            if jobs is None:
                runner.limit(automatic_jobs(len(tasks), bool(slow_links)))
            for task, result in zip(tasks, runner.run(compute_chunk, tasks), strict=True):
                parts[task.link_id].append(result.rows)
                model_flags |= result.model_flags
                if spool is not None and result.profiles is not None:
                    spool.append(result.profiles)
            del tasks
    except WorkerError as exc:
        raise RunError(str(exc)) from exc
    results = _results_table(list(parts.items()))

    link_records: list[dict[str, object]] = []
    for link in doc.links:
        tx = _end(scenario, link.tx, patterns)
        rx = _end(scenario, link.rx, patterns)
        radios = _radios(link, tx, rx)
        chosen = link_models[link.id]
        link_records.append(
            {
                "id": link.id,
                "tx": link.tx,
                "rx": link.rx,
                "frequency_hz": link.frequency_hz,
                "margin_mode": radios.margin_mode,
                "required_snr_db": radios.required_snr_db,
                "sensitivity_dbm": radios.sensitivity_dbm,
                "marginal_margin_db": marginal_limit_db(
                    {"marginal_margin_db": link.marginal_margin_db}
                ),
                "noise": None
                if radios.noise is None
                else {
                    "system_temperature_k": radios.noise.system_temperature_k,
                    "bandwidth_hz": radios.noise.bandwidth_hz,
                    "noise_power_dbm": radios.noise.noise_power_dbm,
                },
                "measured": None
                if link.measured is None
                else {
                    "path": str(link.measured.path),
                    "time_base": link.measured.time_base,
                    "clock_offset_s": link.measured.clock_offset_s,
                    "column": link.measured.value.column,
                    "quantity": link.measured.value.quantity,
                    "unit": link.measured.value.unit,
                    "rows": measured[link.id].rows,
                    "rows_with_a_value": int(measured[link.id].level.size),
                },
                "cross_polar_cap_db": min(
                    tx.antenna.cross_polar_limit_db, rx.antenna.cross_polar_limit_db
                ),
                "propagation": {
                    "primary": _selection_record(chosen[0]),
                    "additional": [_selection_record(s) for s in chosen[1:]],
                    "strict": strict,
                },
                "tx_pattern": _pattern_info(tx.pattern),
                "rx_pattern": _pattern_info(rx.pattern),
            }
        )

    inputs: list[InputFile] = []
    scenario_sha, scenario_size = _hash_file(scenario.source)
    for platform_id, trajectory in sorted(logs.items()):
        src = trajectory.source
        inputs.append(InputFile(f"log {platform_id}", src.path, src.sha256, src.size_bytes))
    for link_id, series in sorted(measured.items()):
        src = series.source
        inputs.append(InputFile(f"measured {link_id}", src.path, src.sha256, src.size_bytes))
    for ref, pattern in sorted(patterns.items()):
        if pattern.info.sha256 is not None:
            path = Path(pattern.info.name)
            inputs.append(InputFile(f"pattern {ref}", path, *_hash_file(path)))
    if terrain is not None:
        for role, path in terrain.files():
            inputs.append(InputFile(role, path, *_hash_file(path)))
    for name, path in sorted(doc.environment.geoid_grids.items()):
        if path.is_file():
            inputs.append(InputFile(f"geoid grid {name}", path, *_hash_file(path)))
    if doc.scenario.leap_seconds.file is not None:
        path = doc.scenario.leap_seconds.file
        inputs.append(InputFile("leap seconds", path, *_hash_file(path)))
    versions = software_versions()
    if terrain is not None:
        gdal = terrain.describe()["gdal"]
        assert isinstance(gdal, dict)
        versions.update({str(k): str(v) for k, v in gdal.items()})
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
        "timeline": {
            **timelines.describe(),
            "terrain_step_limit": None if binding is None else binding.describe(),
        },
        "terrain": None if terrain is None else terrain.describe(),
        "leap_seconds": {
            **table.describe(),
            "assumption_used": assumption_used,
            "entries": [[day.isoformat(), offset] for day, offset in table.entries],
        },
        "platforms": [_platform_record(scenario, pid, logs, timelines) for pid in on_links],
        "links": link_records,
        "flags": dict(sorted({**FLAG_DESCRIPTIONS, **_model_flag_texts(model_flags)}.items())),
        "columns": {c.name: c.description for c in results.columns},
    }
    try:
        buildings = None if terrain is None else buildings_table(terrain)
    except TerrainError as exc:
        raise RunError(f"environment: {exc}") from exc
    if spool is not None:
        spool.finish(run_id)
    return RunOutput(
        results,
        manifest,
        run_id,
        _tracks_table(scenario, logs, timelines),
        _measured_table(scenario, measured, timelines),
        spool,
        patterns_table(patterns),
        buildings,
    )
