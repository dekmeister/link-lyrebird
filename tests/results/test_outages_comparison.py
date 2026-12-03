"""Outage intervals and comparison statistics, by hand (Stage 11; decision 0023)."""

import json
import math
from datetime import timedelta
from pathlib import Path

import numpy as np
import pytest
from synthetic.logs import circular_orbit, sample_times_ns
from synthetic.scenarios import EPOCH, GCS, write_link_scenario

from link_lyrebird.cli.main import EXIT_OK, main
from link_lyrebird.pipeline import compute_run
from link_lyrebird.results.exports.outages import outage_intervals
from link_lyrebird.scenario import ScenarioError, load_scenario

NAN, INF = math.nan, math.inf


@pytest.mark.unit
@pytest.mark.req("CONV-13.2-09")
def test_outage_intervals_by_hand() -> None:
    """Steps of 2 s from step 10; threshold 3 dB. Step k covers (k +/- 1/2) x 2 s.

    k:      10   11   12   13   14   15   16   17   18   19
    margin:  1    3    2  -inf  nan  nan   2    5  2.9  -1
    Below (strictly < 3): 10 | 12, 13 | 16 | 18, 19. 3 itself is not below.
    """
    margin = np.array([1, 3, 2, -INF, NAN, NAN, 2, 5, 2.9, -1])
    got = outage_intervals(np.arange(10, 20), margin, 2.0, 3.0)
    assert [(x.kind, x.start_s, x.end_s, x.duration_s, x.before, x.after) for x in got] == [
        ("outage", 19.0, 21.0, 2.0, "run_edge", "above"),
        ("outage", 23.0, 27.0, 4.0, "above", "no_data"),
        ("no_data", 27.0, 31.0, 4.0, "below", "below"),
        ("outage", 31.0, 33.0, 2.0, "no_data", "above"),
        ("outage", 35.0, 39.0, 4.0, "above", "run_edge"),
    ]
    assert [x.lowest_margin_db for x in got if x.kind == "outage"] == [1, -INF, 2, -1]
    assert outage_intervals(np.arange(3), np.array([5.0, 6.0, 3.0]), 2.0, 3.0) == []


OFFSET_DB, NOISE_DB = 2.5, 1.0
NOISE = (1.0, -1.0, -1.0, 1.0)  # zero mean and unit RMS over every whole cycle


def _scenario(folder: Path, extra: str = "") -> Path:
    """A 40 s orbit at 10 Hz with isotropic antennas, and one measured sample per 1 s step."""
    orbit = circular_orbit(*GCS, 2000.0, 60.0)
    path = write_link_scenario(
        folder,
        orbit,
        sample_times_ns(0, 100_000_000, 401),
        scenario_keys="  gap_limit: 0.5 s\n  analysis_step: 1 s\n",
        link_extra="    measured: {path: logs/rssi.csv, time_base: UTC" + extra + ",\n"
        "      time: {column: utc, format: iso8601},\n"
        "      value: {column: rssi, quantity: rx_power, unit: dBW}}\n",
    )
    return path


def _write_rssi(folder: Path, predicted_dbm: np.ndarray, shift_s: float, sign: float) -> None:
    """One dBW sample per step for steps 1 to 32 (8 whole noise cycles), and an empty cell."""
    lines = ["utc,rssi"]
    for k in range(1, 33):
        level = predicted_dbm[k] + sign * (OFFSET_DB + NOISE_DB * NOISE[k % 4])
        at = EPOCH + timedelta(seconds=k - shift_s)
        lines.append(f"{at:%Y-%m-%dT%H:%M:%SZ},{float(level) - 30.0!r}")
    lines.append("2026-01-01T00:00:38Z,")
    (folder / "logs" / "rssi.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.construct
@pytest.mark.req("CONV-13.2-10")
@pytest.mark.req("CONV-13.1-09")
@pytest.mark.req("CONV-3.1-07")
@pytest.mark.parametrize("sign", [1.0, -1.0])
@pytest.mark.parametrize("shift_s", [0.0, 5.0])
def test_known_offset_and_noise_give_known_bias_and_rms(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], sign: float, shift_s: float
) -> None:
    """measured = predicted + s (2.5 + n), n = +/-1 with zero mean over whole cycles:
    bias = 2.5 s, std = 1, rms = sqrt(2.5^2 + 1) = 2.6926 dB. 1e-9 dB is float rounding
    through dBW text. The log is 5 s slow in one case and clock_offset puts it right."""
    extra = f", clock_offset: {shift_s} s" if shift_s else ""
    path = _scenario(tmp_path, extra)
    logs = tmp_path / "logs"
    (logs / "rssi.csv").write_text("utc,rssi\n2026-01-01T00:00:05Z,-90\n", encoding="utf-8")
    predicted = np.asarray(
        compute_run(load_scenario(path)).table.column("rx_power_mean_dbm").values, dtype=np.float64
    )
    _write_rssi(tmp_path, predicted, shift_s, sign)
    assert main(["run", str(path), "--out", str(tmp_path / "r")]) == EXIT_OK
    capsys.readouterr()
    assert main(["export", "comparison", str(tmp_path / "r")]) == EXIT_OK
    result = json.loads(capsys.readouterr().out)["links"][0]
    assert result["steps_compared"] == 32 and result["steps_excluded_no_measurement"] == 9
    assert abs(result["bias_db"] - sign * OFFSET_DB) < 1e-9
    assert abs(result["standard_deviation_db"] - NOISE_DB) < 1e-9
    assert abs(result["rms_error_db"] - math.sqrt(OFFSET_DB**2 + NOISE_DB**2)) < 1e-9


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-04")
@pytest.mark.req("CONV-13.1-09")
def test_measured_samples_are_averaged_in_watts(tmp_path: Path) -> None:
    """-60 dBm (1 nW) and -70 dBm (0.1 nW): mean 0.55 nW = -62.5964 dBm, not -65 dBm."""
    path = _scenario(tmp_path)
    (tmp_path / "logs" / "rssi.csv").write_text(
        "utc,rssi\n2026-01-01T00:00:03.1Z,-90\n2026-01-01T00:00:03.2Z,-100\n"
        "2026-01-01T00:00:03.3Z,nan\n",
        encoding="utf-8",
    )
    out = compute_run(load_scenario(path))
    assert out.measured is not None
    row = 3
    assert out.measured.column("measured_samples").values[row] == 2
    mean = float(np.asarray(out.measured.column("measured_rx_power_mean_dbm").values)[row])
    assert abs(mean - 10 * math.log10(0.55e-9 / 1e-3)) < 1e-9
    assert float(np.asarray(out.measured.column("measured_rx_power_min_dbm").values)[row]) == -70
    empty = np.asarray(out.measured.column("measured_rx_power_mean_dbm").values, dtype=float)
    assert np.isnan(np.delete(empty, row)).all()
    inputs = out.manifest["inputs"]
    assert isinstance(inputs, list) and "measured up" in [i["role"] for i in inputs]


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-07")
def test_measured_block_is_checked(tmp_path: Path) -> None:
    path = _scenario(tmp_path)
    text = path.read_text(encoding="utf-8")
    for old, new, message in (
        ("unit: dBW", "unit: counts", "dBm"),
        ("quantity: rx_power, unit: dBW", "quantity: rx_power, unit: dB", "not dB"),
        ("quantity: rx_power, unit: dBW", "quantity: snr, unit: dB", "SNR mode"),
        ("time_base: UTC", "time_base: boot", "boot_epoch_utc"),
        ("{path: logs/rssi.csv,", "{path: logs/rssi.csv, gain: 3,", "gain"),
    ):
        assert old in text
        path.write_text(text.replace(old, new), encoding="utf-8")
        with pytest.raises(ScenarioError, match=message):
            load_scenario(path)
