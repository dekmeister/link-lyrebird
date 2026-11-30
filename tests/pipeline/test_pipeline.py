"""The run pipeline (Stage 6; design doc 11.2; decisions 0010, 0011).

Constructed scenarios whose answers are known: an orbit around a ground
station at constant range, a banked dipole whose look angle follows from the
bank and the depression angle, windows whose worst sample is not the sum of
the separate worst terms, a dropout longer than the gap limit, and the
timeline defaults.
"""

import math
from pathlib import Path

import numpy as np
import pytest
from scipy.integrate import quad
from synthetic.logs import Motion, circular_orbit, coordinated_turn, sample_times_ns
from synthetic.patterns import lobe, write_grid_3d
from synthetic.scenarios import GCS, write_link_scenario

from link_lyrebird.geometry import geodetic_to_ecef, range_azimuth_elevation
from link_lyrebird.linkbudget import Radios
from link_lyrebird.pipeline import (
    RESULT_COLUMNS,
    FastTerms,
    RunError,
    Timelines,
    aggregate_link,
    compute_run,
)
from link_lyrebird.scenario import ScenarioError, load_scenario

C = 299_792_458.0
F_HZ = 1.35e9
SECOND_NS = 1_000_000_000


def fsl(d_m: float) -> float:
    """Free-space loss by the closed form 20 log10(4 pi d f / c), independent of link-lyrebird."""
    return 20.0 * math.log10(4.0 * math.pi * d_m * F_HZ / C)


def col(out: object, name: str) -> np.ndarray:
    return np.asarray(out.table.column(name).values)  # type: ignore[attr-defined]


def orbit(height_above_gcs_m: float = 1000.0) -> Motion:
    return circular_orbit(GCS[0], GCS[1], GCS[2] + height_above_gcs_m, 2000.0, 60.0)


@pytest.mark.construct
@pytest.mark.req("CONV-11.2-03")
@pytest.mark.req("CONV-6-01")
def test_isotropic_orbit_gives_the_hand_calculated_constant_power(tmp_path: Path) -> None:
    """PLAN.md Stage 6: an aircraft on a circular orbit around a ground station,
    both isotropic, gives constant received power equal to the hand calculation.

    The orbit is a circle in the horizontal plane of a point 1000 m above the
    station along its ellipsoid normal, so the range is sqrt(2000^2 + 1000^2) =
    2236.068 m at every instant. Both antennas are RHCP (matched, 0 dB), so
    P_r = 40 dBm (10 W) - 2 dB - L_fs(2236.068 m) - 1.5 dB = -66.63 dBm.
    Tolerance 1e-6 dB: positions come through 17-digit text and ECEF
    conversions (~1e-9 m).
    """
    path = write_link_scenario(tmp_path, orbit(), sample_times_ns(0, SECOND_NS // 10, 601))
    out = compute_run(load_scenario(path))
    d = math.sqrt(2000.0**2 + 1000.0**2)
    expected = 40.0 - 2.0 - fsl(d) - 1.5
    p = col(out, "rx_power_min_dbm")
    assert p.size == 601 and np.isfinite(p).all()
    assert np.allclose(p, expected, rtol=0.0, atol=1e-6)
    assert np.allclose(col(out, "range_at_min_m"), d, rtol=0.0, atol=1e-6)
    assert np.allclose(col(out, "margin_min_db"), expected + 100.0, rtol=0.0, atol=1e-6)
    # RHCP to RHCP: 0 dB up to rounding of the unit field vectors (~1e-16 in PLF).
    assert np.allclose(col(out, "polarisation_loss_at_min_db"), 0.0, rtol=0.0, atol=1e-12)
    assert np.all(col(out, "samples") == 1)  # default analysis step = fast step


def depression_and_bank(motion: Motion, t: np.ndarray) -> tuple[np.ndarray, float]:
    """Depression angle of the station from the aircraft (local NED, Stage 2) and the bank."""
    station = np.asarray(geodetic_to_ecef(math.radians(GCS[0]), math.radians(GCS[1]), GCS[2]))
    _, _, elevation = range_azimuth_elevation(motion.position(t), station)
    assert motion.ypr_deg is not None
    bank = float(motion.ypr_deg(t)[2][0])
    return -np.degrees(elevation), bank


@pytest.mark.construct
@pytest.mark.req("CONV-11.2-03")
def test_banked_dipole_reproduces_the_analytic_gain(tmp_path: Path) -> None:
    """PLAN.md Stage 6: the orbit with a dipole on a banked aircraft reproduces the
    analytic gain variation.

    The aircraft flies a coordinated turn (bank 10.4 deg, right wing down)
    around the station, which is therefore abeam to the right. The dipole is
    top-mounted (zero mounting: axis up, out of the top of the aircraft).
    Banking tilts the axis toward the station by the bank angle, and the
    station lies below the horizontal by the depression angle eps, so the
    angle between the axis and the station is

        theta = 90 deg - bank + eps,

    and the gain is the closed-form dipole D0 [cos((pi/2) cos theta) / sin theta]^2
    with D0 = 1.6409 (2.1506 dBi; Stage 5 checks it). A sign error (axis tilted
    away) gives theta = 90 + bank + eps, about 3 dB different here. The station
    is RHCP, so the polarisation loss is the circular-to-linear 3.0103 dB.
    Tolerance 1e-6 dB: the station is abeam to within the meridian convergence
    over 2 km (0.01 deg), which changes theta only in second order.
    """
    motion = coordinated_turn(GCS[0], GCS[1], GCS[2] + 1000.0, 2000.0, 60.0)
    times = sample_times_ns(0, SECOND_NS // 10, 301)
    path = write_link_scenario(
        tmp_path,
        motion,
        times,
        uav_pattern="{parametric: half_wave_dipole}",
        uav_polarisation="linear_z",
    )
    out = compute_run(load_scenario(path))
    t = col(out, "time_s")
    eps, bank = depression_and_bank(motion, t)
    theta = np.radians(90.0 - bank + eps)
    # D0 by numerical integration of U(theta) sin(theta), as in the Stage 5 test.
    integral, _ = quad(
        lambda x: (math.cos(0.5 * math.pi * math.cos(x)) / math.sin(x)) ** 2 * math.sin(x),
        1e-12,
        math.pi - 1e-12,
        epsabs=1e-14,
    )
    d0 = 2.0 / integral
    expected = 10 * np.log10(d0 * (np.cos(0.5 * np.pi * np.cos(theta)) / np.sin(theta)) ** 2)
    got = col(out, "rx_gain_at_min_dbi")
    assert np.allclose(got, expected, rtol=0.0, atol=1e-6)
    wrong = np.radians(90.0 + bank + eps)
    wrong_gain = 10 * np.log10(d0 * (np.cos(0.5 * np.pi * np.cos(wrong)) / np.sin(wrong)) ** 2)
    assert np.all(np.abs(got - wrong_gain) > 1.0)
    assert np.allclose(col(out, "polarisation_loss_at_min_db"), 10 * math.log10(2), atol=1e-9)
    # Terms add up to the received power in every row.
    total = (
        col(out, "tx_power_dbm")
        - col(out, "tx_feeder_loss_db")
        + col(out, "tx_gain_at_min_dbi")
        - col(out, "basic_loss_at_min_db")
        - col(out, "polarisation_loss_at_min_db")
        + col(out, "rx_gain_at_min_dbi")
        - col(out, "rx_feeder_loss_db")
    )
    assert np.allclose(total, col(out, "rx_power_min_dbm"), rtol=0.0, atol=1e-9)


def rolling_orbit() -> Motion:
    """A tight orbit (R 200 m, 60 m/s, 100 m above the station) rocking its wings:
    roll = 25 deg sin(2 pi t / 0.7 s). The azimuth from the station turns at
    0.3 rad/s (17 deg/s)."""
    base = circular_orbit(GCS[0], GCS[1], GCS[2] + 100.0, 200.0, 60.0)
    assert base.ypr_deg is not None
    base_ypr = base.ypr_deg

    def ypr(t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        yaw, pitch, _ = base_ypr(t)
        return yaw, pitch, 25.0 * np.sin(2.0 * np.pi * np.asarray(t) / 0.7)

    return Motion("rolling orbit", base.position, ypr)


def ripple(theta: np.ndarray, phi: np.ndarray) -> np.ndarray:
    """Ground pattern with a 10 deg azimuth ripple: 3 sin(36 phi) sin^2(theta) dBi.

    The aircraft sweeps one ripple period in about 0.58 s; sin^2 keeps each pole
    single-valued."""
    return 3.0 * np.sin(36.0 * phi) * np.sin(theta) ** 2


@pytest.mark.construct
@pytest.mark.req("CONV-11.2-06")
@pytest.mark.req("CONV-6-02")
def test_worst_is_the_lowest_per_sample_sum_not_the_sum_of_minima(tmp_path: Path) -> None:
    """PLAN.md Stage 6 (decision 0011): two antennas whose lowest gains fall on
    different fast samples give a worst margin equal to the lowest per-sample
    sum, not the sum of the separate minima; the worst row's terms add up.

    The aircraft's dipole gain rocks with a 0.7 s roll, and the ground
    station's gain ripples as the aircraft sweeps its 10 deg azimuth ripple
    (0.58 s period). With a 1 s analysis step over 0.1 s fast samples the two
    minima fall on different samples in most windows.
    """
    write_grid_3d(tmp_path / "ripple.csv", ripple, theta_step_deg=1.0, phi_step_deg=1.0)
    path = write_link_scenario(
        tmp_path,
        rolling_orbit(),
        sample_times_ns(0, SECOND_NS // 10, 301),
        scenario_keys="  gap_limit: 0.5 s\n  analysis_step: 1 s\n",
        gcs_pattern="ripple.csv",
        uav_pattern="{parametric: half_wave_dipole}",
        uav_polarisation="linear_z",
        gcs_polarisation="rhcp",
    )
    scenario = load_scenario(path)
    out = compute_run(scenario)
    # Rebuild the per-sample series from the same run's fast terms.
    from link_lyrebird.ingest import ingest_platform
    from link_lyrebird.pipeline import _end, _fast_step, _radios, _timelines, _track
    from link_lyrebird.pipeline import fast_terms as compute_fast

    logs = {"uav1": ingest_platform(scenario, "uav1")}
    epoch = 0
    timelines = _timelines(scenario, _fast_step(scenario, logs), epoch)
    doc = scenario.document
    tracks = {p.id: _track(scenario, p, logs, timelines) for p in doc.platforms}
    patterns: dict[str, object] = {}
    link = doc.links[0]
    tx, rx = _end(scenario, link.tx, patterns), _end(scenario, link.rx, patterns)  # type: ignore[arg-type]
    radios = _radios(link, tx, rx)
    fast = compute_fast(tx, rx, tracks["gcs"], tracks["uav1"], F_HZ, radios)
    from link_lyrebird.timeline.grid import window_bounds

    lo, hi = window_bounds(timelines.fast_t_s, timelines.analysis_t_s, 1.0)
    worst = col(out, "rx_power_min_dbm")
    differs = 0
    for i in range(lo.size):
        window = slice(lo[i], hi[i])
        p = fast.rx_power_dbm[window]
        if np.isnan(p).any():
            assert np.isnan(worst[i])
            continue
        assert worst[i] == p.min()
        separate = (
            radios.tx_power_dbm
            - radios.tx_feeder_loss_db
            + fast.tx_gain_dbi[window].min()
            - fast.basic_loss_db[window].max()
            - fast.polarisation_loss_db[window].max()
            + fast.rx_gain_dbi[window].min()
            - radios.rx_feeder_loss_db
        )
        assert separate <= worst[i] + 1e-12
        if separate < worst[i] - 0.1:
            differs += 1
    assert differs >= 10, "the construction should separate the minima in most windows"
    total = (
        col(out, "tx_power_dbm")
        - col(out, "tx_feeder_loss_db")
        + col(out, "tx_gain_at_min_dbi")
        - col(out, "basic_loss_at_min_db")
        - col(out, "polarisation_loss_at_min_db")
        + col(out, "rx_gain_at_min_dbi")
        - col(out, "rx_feeder_loss_db")
    )
    ok = np.isfinite(worst)
    assert np.allclose(total[ok], worst[ok], rtol=0.0, atol=1e-9)
    assert np.allclose(col(out, "margin_min_db")[ok], worst[ok] + 100.0, rtol=0.0, atol=1e-12)
    best = col(out, "rx_power_max_dbm")
    assert np.all(best[ok] >= col(out, "rx_power_mean_dbm")[ok])
    assert np.all(col(out, "rx_power_mean_dbm")[ok] >= worst[ok])


def manual_timelines(fast_t: np.ndarray, analysis_t: np.ndarray, step: float) -> Timelines:
    return Timelines(0, 1.0, 1.0, "test", step, "test", {}, fast_t, analysis_t)


def manual_terms(p_dbm: list[float]) -> FastTerms:
    n = len(p_dbm)
    zeros = np.zeros(n)
    return FastTerms(
        range_m=zeros + 1000.0,
        tx_theta_rad=zeros,
        tx_phi_rad=zeros,
        rx_theta_rad=zeros,
        rx_phi_rad=zeros,
        tx_gain_dbi=zeros,
        rx_gain_dbi=zeros,
        polarisation_loss_db=zeros,
        free_space_loss_db=zeros,
        basic_loss_db=zeros,
        rx_power_dbm=np.asarray(p_dbm, dtype=np.float64),
        ground_reflection_loss_db=zeros + np.nan,  # no two-ray model (decision 0021)
        tx_reflection_gain_dbi=zeros + np.nan,
        rx_reflection_gain_dbi=zeros + np.nan,
        reasons={"missing_rx_position": np.isnan(np.asarray(p_dbm))},
    )


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-03")
@pytest.mark.req("CONV-11.2-06")
def test_mean_is_the_mean_of_received_powers_in_watts() -> None:
    """PLAN.md Stage 6: the linear-mean margin of a window equals the hand-computed
    mean of the per-sample received powers in watts.

    Window 1: -60, -63, -70, -80 dBm = 1e-9, 5.011872e-10, 1e-10, 1e-11 W;
    mean 4.027968e-10 W = 10 log10(4.027968e-10 / 1e-3) = -63.94913 dBm.
    The mean of the dB values would be -68.25 dBm, 4.3 dB lower.
    Window 2 holds a missing sample: no result.
    """
    radios = Radios(30.0, 0.0, 0.0, None, None, -100.0)
    terms = manual_terms([-60.0, -63.0, -70.0, -80.0, -61.0, np.nan, -62.0, -63.0])
    fast_t = np.arange(8) * 0.25 - 0.375
    timelines = manual_timelines(fast_t, np.array([0.0, 1.0]), 1.0)
    rows = aggregate_link(terms, radios, timelines, frozenset(), lambda t: [set() for _ in t])
    mean = rows.values["rx_power_mean_dbm"]
    assert mean[0] == pytest.approx(-63.94913, abs=1e-5)
    assert rows.values["margin_mean_db"][0] == pytest.approx(-63.94913 + 100.0, abs=1e-5)
    assert rows.values["rx_power_min_dbm"][0] == -80.0
    assert rows.values["rx_power_max_dbm"][0] == -60.0
    assert np.isnan(mean[1]) and np.isnan(rows.values["margin_min_db"][1])
    assert rows.flags[1] == ("missing_rx_position",)
    assert rows.values["samples"].tolist() == [4, 4]
    # The worst sample's time is recorded.
    assert rows.values["time_at_min_s"][0] == fast_t[3]


@pytest.mark.unit
def test_window_with_a_dipole_null_has_minus_infinity_not_null() -> None:
    radios = Radios(30.0, 0.0, 0.0, None, None, -100.0)
    terms = manual_terms([-np.inf, -60.0])
    timelines = manual_timelines(np.array([-0.25, 0.25]), np.array([0.0]), 1.0)
    rows = aggregate_link(terms, radios, timelines, frozenset(), lambda t: [set() for _ in t])
    assert rows.values["rx_power_min_dbm"][0] == -np.inf
    # Mean of 0 W and 1e-9 W = 5e-10 W = -63.0103 dBm.
    assert rows.values["rx_power_mean_dbm"][0] == pytest.approx(-63.0103, abs=1e-4)
    all_null = aggregate_link(
        manual_terms([-np.inf, -np.inf]),
        radios,
        timelines,
        frozenset(),
        lambda t: [set() for _ in t],
    )
    assert all_null.values["rx_power_mean_dbm"][0] == -np.inf


@pytest.mark.construct
@pytest.mark.req("CONV-13.1-03")
@pytest.mark.req("CONV-3.3-03")
def test_dropout_longer_than_the_gap_limit_gives_null_steps(tmp_path: Path) -> None:
    """PLAN.md Stage 6: a log with a one-minute dropout longer than the gap limit
    gives null steps for the dropout and valid steps on both sides.

    1 Hz log from 0 s to 180 s with the samples from 61 s to 120 s removed: the
    last sample before the gap is at 60 s and the next at 121 s. With a 0.5 s
    gap limit... the log's median interval (1 s) is the fast step, so the gap
    limit must be at least 1 s: 1.5 s here. Steps 61..120 are null, flagged
    missing_rx_position and missing_rx_attitude; 60 and 121 are valid.
    """
    path = write_link_scenario(
        tmp_path,
        orbit(),
        sample_times_ns(0, SECOND_NS, 181),
        scenario_keys="  gap_limit: 1.5 s\n",
        log_rows=slice(61, 121),
    )
    out = compute_run(load_scenario(path))
    t = col(out, "time_s")
    p = col(out, "rx_power_min_dbm")
    flags = out.table.column("flags").values
    gap = (t > 60.0) & (t < 121.0)
    assert np.count_nonzero(gap) == 60
    assert np.isnan(p[gap]).all()
    assert np.isfinite(p[~gap]).all()
    for i in np.flatnonzero(gap):
        assert flags[i] == ("missing_rx_attitude", "missing_rx_position")
    for name in RESULT_COLUMNS[4:-1]:
        values = col(out, name)
        if name in ("tx_power_dbm", "tx_feeder_loss_db", "rx_feeder_loss_db", "propagation_mode"):
            continue
        assert np.isnan(values[gap]).all(), name  # null, never zero


@pytest.mark.unit
@pytest.mark.req("CONV-11.2-04")
@pytest.mark.req("CONV-11.2-11")
def test_gap_limit_is_required_and_steps_default(tmp_path: Path) -> None:
    """PLAN.md Stage 6: a scenario without a gap limit fails validation; one
    without an analysis step uses the fast step, and the manifest records both."""
    path = write_link_scenario(
        tmp_path, orbit(), sample_times_ns(0, SECOND_NS // 5, 51), scenario_keys=""
    )
    with pytest.raises(ScenarioError, match="gap_limit"):
        load_scenario(path)
    path = write_link_scenario(tmp_path, orbit(), sample_times_ns(0, SECOND_NS // 5, 51))
    out = compute_run(load_scenario(path))
    timeline = out.manifest["timeline"]
    assert isinstance(timeline, dict)
    assert timeline["fast_step_s"] == 0.2  # the log's median interval, exactly
    assert timeline["analysis_step_s"] == 0.2
    assert "default" in timeline["fast_step_source"]
    assert "default" in timeline["analysis_step_source"]
    assert timeline["gap_limit_s"] == 0.5
    # A requested fast step finer than the log is raised to the log's interval;
    # an analysis step finer than the fast step is an error.
    path = write_link_scenario(
        tmp_path,
        orbit(),
        sample_times_ns(0, SECOND_NS // 5, 51),
        scenario_keys="  gap_limit: 0.5 s\n  fast_step: 0.05 s\n  analysis_step: 1 s\n",
    )
    timeline = compute_run(load_scenario(path)).manifest["timeline"]
    assert isinstance(timeline, dict)
    assert timeline["fast_step_s"] == 0.2 and "raised" in timeline["fast_step_source"]
    assert timeline["analysis_step_s"] == 1.0
    path = write_link_scenario(
        tmp_path,
        orbit(),
        sample_times_ns(0, SECOND_NS // 5, 51),
        scenario_keys="  gap_limit: 0.5 s\n  analysis_step: 0.1 s\n",
    )
    with pytest.raises(RunError, match="finer than the fast step"):
        compute_run(load_scenario(path))


@pytest.mark.unit
@pytest.mark.req("CONV-10.3-03")
def test_model_selection_rules_at_load_and_run(tmp_path: Path) -> None:
    times = sample_times_ns(0, SECOND_NS, 11)
    # P.528 needs its parameters (no defaults) and a geoid grid for its MSL heights.
    path = write_link_scenario(tmp_path, orbit(), times, primary="{model: itu_p528}")
    with pytest.raises(ScenarioError, match="needs msl_datum, polarisation"):
        load_scenario(path)
    path = write_link_scenario(
        tmp_path,
        orbit(),
        times,
        primary="{model: itu_p528, time_percent: 50, polarisation: vertical, msl_datum: EGM96}",
    )
    with pytest.raises(ScenarioError, match="has no geoid grid"):
        load_scenario(path)
    # Free space takes no time percentage; unknown models are load errors.
    path = write_link_scenario(
        tmp_path, orbit(), times, primary="{model: itu_p525, time_percent: 50}"
    )
    with pytest.raises(ScenarioError, match="does not take time_percent"):
        load_scenario(path)
    path = write_link_scenario(tmp_path, orbit(), times, primary="{model: itu_p999}")
    with pytest.raises(ScenarioError, match="unknown model"):
        load_scenario(path)
    # P.526 is planned: it validates with P.528 but not with free space, and a run refuses it.
    path = write_link_scenario(
        tmp_path, orbit(), times, link_extra="      additional: [{model: itu_p526_obstacles}]\n"
    )
    with pytest.raises(ScenarioError, match="cannot be combined with primary 'itu_p525'"):
        load_scenario(path)
    path = write_link_scenario(
        tmp_path, orbit(), times, gcs_pattern="{parametric: itu_f1336_omni, peak_gain: 6 dBi}"
    )
    with pytest.raises(RunError, match="not implemented yet"):
        compute_run(load_scenario(path))


@pytest.mark.unit
def test_logs_without_attitude_or_time_span_are_refused(tmp_path: Path) -> None:
    times = sample_times_ns(0, SECOND_NS, 11)
    no_attitude = Motion("no attitude", orbit().position, None)
    path = write_link_scenario(tmp_path, no_attitude, times)
    with pytest.raises(RunError, match="no attitude"):
        compute_run(load_scenario(path))
    path = write_link_scenario(tmp_path / "two", orbit(), times)
    text = path.read_text(encoding="utf-8").replace(
        "tx: gcs/mast\n    rx: uav1/ant", "tx: gcs/mast\n    rx: gcs/rx2"
    )
    text = text.replace(
        "        radio: {tx_power: 10 W, feeder_loss: 2 dB}\n",
        "        radio: {tx_power: 10 W, feeder_loss: 2 dB}\n"
        "      - id: rx2\n        lever_arm_body: [0 m, 0 m, -5 m]\n"
        "        mounting_ypr: [0 deg, 0 deg, 0 deg]\n        pattern: {parametric: isotropic}\n"
        "        polarisation: rhcp\n        radio: {feeder_loss: 0 dB, sensitivity: -90 dBm}\n",
    )
    path.write_text(text, encoding="utf-8")
    with pytest.raises(RunError, match="no time span"):
        compute_run(load_scenario(path))


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-04")
@pytest.mark.req("CONV-5.2-05")
def test_pattern_flags_and_provenance_reach_the_results(tmp_path: Path) -> None:
    write_grid_3d(
        tmp_path / "p.csv",
        lobe(90.0, 0.0),
        frequency="2.4 GHz",
        band="2.3 GHz to 2.5 GHz",
        provenance="installed",
    )
    path = write_link_scenario(
        tmp_path, orbit(), sample_times_ns(0, SECOND_NS, 11), gcs_pattern="p.csv"
    )
    out = compute_run(load_scenario(path))
    assert all("tx_pattern_out_of_band" in row for row in out.table.column("flags").values)
    links = out.manifest["links"]
    assert isinstance(links, list)
    assert links[0]["tx_pattern"]["provenance"] == "installed"
    assert links[0]["rx_pattern"]["provenance"] == "parametric"
    inputs = out.manifest["inputs"]
    assert isinstance(inputs, list)
    assert [entry["role"] for entry in inputs] == ["log uav1", "pattern gcs/mast"]


def write_gps_log(path: Path, start_gps_s: int, count: int) -> None:
    """A fixed-position 1 Hz log in GPS seconds, written directly (no UTC conversion)."""
    rows = ["gps_time_s,lat_deg,lon_deg,height_m,yaw_deg,pitch_deg,roll_deg"]
    rows += [f"{start_gps_s + k},-29.99,140.0,1215.0,0,0,0" for k in range(count)]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-06")
def test_leap_second_assumption_is_refused_by_default_then_recorded_and_flagged(
    tmp_path: Path,
) -> None:
    """Decision 0010, owner amendment 1. Epoch 2027-07-01 is after the built-in
    table's expiry (2027-06-28). GPS seconds 1498435218 = 2027-07-01T00:00:00 UTC
    with GPS - UTC = 18 s: days from 1980-01-06 to 2027-07-01 = 17343;
    17343 x 86400 + 18 = 1498435218."""
    path = write_link_scenario(tmp_path, orbit(), sample_times_ns(0, SECOND_NS, 11))
    write_gps_log(tmp_path / "logs" / "uav1.csv", 1498435218, 20)
    text = path.read_text(encoding="utf-8").replace("2026-01-01T00:00:00Z", "2027-07-01T00:00:00Z")
    path.write_text(text, encoding="utf-8")
    with pytest.raises(RunError, match="expiry"):
        compute_run(load_scenario(path))
    path.write_text(
        text.replace(
            "  gap_limit: 0.5 s\n",
            "  gap_limit: 1.5 s\n  leap_seconds: {assume_none_after_expiry: true}\n",
        ),
        encoding="utf-8",
    )
    out = compute_run(load_scenario(path))
    assert col(out, "time_s")[0] == 0.0  # the log's first sample is the epoch
    assert all("leap_second_assumed" in row for row in out.table.column("flags").values)
    leap = out.manifest["leap_seconds"]
    assert isinstance(leap, dict)
    assert leap["assume_none_after_expiry"] is True and leap["assumption_used"] is True
    assert leap["expires"] == "2027-06-28"


@pytest.mark.unit
@pytest.mark.req("CONV-13.1-02")
@pytest.mark.req("CONV-2-05")
def test_columns_carry_units_and_the_manifest_records_inputs(tmp_path: Path) -> None:
    path = write_link_scenario(tmp_path, orbit(), sample_times_ns(0, SECOND_NS, 11))
    out = compute_run(load_scenario(path))
    assert tuple(out.table.names()) == RESULT_COLUMNS
    manifest = out.manifest
    assert manifest["run_id"] == str(manifest["inputs_sha256"])[:16]
    scenario = manifest["scenario"]
    assert isinstance(scenario, dict)
    assert scenario["text"] == path.read_text(encoding="utf-8")
    software = manifest["software"]
    assert isinstance(software, dict) and "link-lyrebird" in software and "numpy" in software
    link = manifest["links"][0]  # type: ignore[index]
    assert link["propagation"]["primary"]["standard"].startswith("ITU-R P.525")
    # The run identifier depends on the inputs' content: one changed log byte changes it.
    log = tmp_path / "logs" / "uav1.csv"
    data = bytearray(log.read_bytes())
    i = data.rindex(b"0,")
    data[i] = ord("1") if data[i] == ord("0") else ord("0")
    log.write_bytes(bytes(data))
    other = compute_run(load_scenario(path))
    assert other.manifest["inputs_sha256"] != manifest["inputs_sha256"]
