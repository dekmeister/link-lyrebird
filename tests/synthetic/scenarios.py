"""Scenario folders for pipeline tests (Stage 6).

:func:`write_link_scenario` writes a scenario with one fixed ground station
(``gcs``, antenna ``mast``) and one aircraft (``uav1``, antenna ``ant``)
flying a synthetic motion, joined by one free-space link from ``gcs/mast`` to
``uav1/ant``. Every key is spelled out in the YAML so a test reads as the
scenario it runs.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from synthetic.logs import Motion, write_log

EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
GCS = (-30.0, 140.0, 215.0)


def write_link_scenario(
    folder: Path,
    motion: Motion,
    times_ns: np.ndarray,
    *,
    scenario_keys: str = "  gap_limit: 0.5 s\n",
    gcs_pattern: str = "{parametric: isotropic}",
    gcs_polarisation: str = "rhcp",
    uav_pattern: str = "{parametric: isotropic}",
    uav_polarisation: str = "rhcp",
    uav_mounting: str = "[0 deg, 0 deg, 0 deg]",
    rx_radio: str = "{feeder_loss: 1.5 dB, sensitivity: -100 dBm}",
    link_extra: str = "",
    primary: str = "{model: itu_p525}",
    log_rows: slice | None = None,
    environment: str = "",
    frequency: str = "1.35 GHz",
) -> Path:
    """Write logs/uav1.csv and scenario.yaml into ``folder``; return the scenario path."""
    (folder / "logs").mkdir(parents=True, exist_ok=True)
    log = folder / "logs" / "uav1.csv"
    write_log(log, motion, EPOCH, times_ns)
    if log_rows is not None:
        lines = log.read_text(encoding="utf-8").splitlines(keepends=True)
        body = lines[1:]
        del body[log_rows]
        log.write_text(lines[0] + "".join(body), encoding="utf-8")
    text = f"""schema_version: 1
scenario:
  name: pipeline-test
  epoch_utc: 2026-01-01T00:00:00Z
{scenario_keys}{environment}
platforms:
  - id: gcs
    position: {{lat: {GCS[0]} deg, lon: {GCS[1]} deg, height: {GCS[2]} m,
               height_datum: WGS84_ellipsoid}}
    attitude_ypr: [0 deg, 0 deg, 0 deg]
    antennas:
      - id: mast
        lever_arm_body: [0 m, 0 m, 0 m]
        mounting_ypr: [0 deg, 0 deg, 0 deg]
        pattern: {gcs_pattern}
        polarisation: {gcs_polarisation}
        radio: {{tx_power: 10 W, feeder_loss: 2 dB}}
  - id: uav1
    trajectory:
      adapter: csv_generic
      path: logs/uav1.csv
      time_base: GPS
      height_datum: WGS84_ellipsoid
      reference_point: imu
    antennas:
      - id: ant
        lever_arm_body: [0 m, 0 m, 0 m]
        mounting_ypr: {uav_mounting}
        pattern: {uav_pattern}
        polarisation: {uav_polarisation}
        radio: {rx_radio}

links:
  - id: up
    tx: gcs/mast
    rx: uav1/ant
    frequency: {frequency}
    propagation:
      primary: {primary}
{link_extra}"""
    path = folder / "scenario.yaml"
    path.write_text(text, encoding="utf-8")
    return path
