"""Scenario keys added in Stage 6: timeline, leap seconds, noise temperatures.

Decisions 0010 and 0011 (timeline and leap-second keys); design doc 6.2
(the noise model's temperatures, which have no default).
"""

from pathlib import Path

import pytest
from scenario.conftest import WriteScenario
from synthetic.logs import circular_orbit, sample_times_ns
from synthetic.scenarios import GCS, write_link_scenario
from timeline.test_leap_second_table import write_iers

from link_lyrebird.ingest import ingest_platform
from link_lyrebird.pipeline import compute_run
from link_lyrebird.scenario import ScenarioError, load_scenario
from link_lyrebird.timeline.leapseconds import BUILT_IN


@pytest.mark.unit
@pytest.mark.req("CONV-6.2-01")
def test_snr_mode_needs_the_noise_temperatures(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    doc = load_scenario(write_scenario(example_yaml)).document
    assert doc.scenario.gap_limit_s == 2.0
    assert doc.scenario.fast_step_s is None
    assert doc.scenario.leap_seconds.file is None
    assert doc.scenario.leap_seconds.assume_none_after_expiry is False
    no_ta = example_yaml.replace("antenna_temperature: 290 K, ", "")
    with pytest.raises(ScenarioError, match="needs antenna_temperature"):
        load_scenario(write_scenario(no_ta))
    no_tp = example_yaml.replace(", feeder_temperature: 290 K}", "}")
    with pytest.raises(ScenarioError, match="needs feeder_temperature"):
        load_scenario(write_scenario(no_tp))
    # No feeder loss: no feeder temperature needed.
    lossless = no_tp.replace("feeder_loss: 1.5 dB, bandwidth", "feeder_loss: 0 dB, bandwidth")
    load_scenario(write_scenario(lossless))
    for key, bad in (("gap_limit: 2 s", "gap_limit: 0 s"), ("gap_limit: 2 s", "gap_limit: 2")):
        with pytest.raises(ScenarioError, match="gap_limit"):
            load_scenario(write_scenario(example_yaml.replace(key, bad)))
    with pytest.raises(ScenarioError, match="leap_seconds"):
        load_scenario(
            write_scenario(
                example_yaml.replace(
                    "  gap_limit: 2 s\n", "  gap_limit: 2 s\n  leap_seconds: {assume: true}\n"
                )
            )
        )


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-06")
def test_a_named_leap_second_file_is_used_and_hashed(tmp_path: Path) -> None:
    motion = circular_orbit(GCS[0], GCS[1], GCS[2] + 1000.0, 2000.0, 60.0)
    path = write_link_scenario(
        tmp_path,
        motion,
        sample_times_ns(0, 1_000_000_000, 11),
        scenario_keys="  gap_limit: 1.5 s\n  leap_seconds: {file: data/leap-seconds.list}\n",
    )
    (tmp_path / "data").mkdir()
    from datetime import date

    write_iers(tmp_path / "data" / "leap-seconds.list", list(BUILT_IN.entries), date(2028, 12, 28))
    scenario = load_scenario(path)
    trajectory = ingest_platform(scenario, "uav1")
    assert trajectory.provenance["leap_seconds"]["expires"] == "2028-12-28"  # type: ignore[index]
    assert trajectory.provenance["leap_second_assumption_used"] is False
    out = compute_run(scenario)
    roles = [entry["role"] for entry in out.manifest["inputs"]]  # type: ignore[union-attr]
    assert "leap seconds" in roles
    assert out.manifest["leap_seconds"]["source"].endswith("leap-seconds.list")  # type: ignore[index]


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-06")
def test_utc_log_after_expiry_records_the_assumption(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    log = tmp_path / "logs" / "uav1.csv"
    rows = ["utc_time,lat_deg,lon_deg,height_m,yaw_deg,pitch_deg,roll_deg"]
    rows += [f"2027-07-01T00:00:{k:02d}Z,-29.99,140.0,1215.0,0,0,0" for k in range(10)]
    log.write_text("\n".join(rows) + "\n", encoding="utf-8")
    text = """schema_version: 1
scenario:
  name: t
  epoch_utc: 2027-07-01T00:00:00Z
  gap_limit: 1.5 s
  leap_seconds: {assume_none_after_expiry: true}
platforms:
  - id: uav1
    trajectory: {adapter: csv_generic, path: logs/uav1.csv, time_base: UTC,
                 height_datum: WGS84_ellipsoid, reference_point: imu}
    antennas:
      - {id: a, lever_arm_body: [0 m, 0 m, 0 m], mounting_ypr: [0 deg, 0 deg, 0 deg],
         pattern: {parametric: isotropic}, polarisation: rhcp,
         radio: {tx_power: 1 W, feeder_loss: 0 dB}}
      - {id: b, lever_arm_body: [0 m, 0 m, 1 m], mounting_ypr: [0 deg, 0 deg, 0 deg],
         pattern: {parametric: isotropic}, polarisation: rhcp,
         radio: {feeder_loss: 0 dB, sensitivity: -90 dBm}}
links:
  - {id: l, tx: uav1/a, rx: uav1/b, frequency: 1 GHz, propagation: {primary: {model: itu_p525}}}
"""
    path = tmp_path / "scenario.yaml"
    path.write_text(text, encoding="utf-8")
    trajectory = ingest_platform(load_scenario(path), "uav1")
    assert trajectory.provenance["leap_second_assumption_used"] is True
    assert float(trajectory.time_s[0]) == 0.0
    path.write_text(
        text.replace("  leap_seconds: {assume_none_after_expiry: true}\n", ""), encoding="utf-8"
    )
    from link_lyrebird.ingest import IngestError

    with pytest.raises(IngestError, match="expiry"):
        ingest_platform(load_scenario(path), "uav1")
