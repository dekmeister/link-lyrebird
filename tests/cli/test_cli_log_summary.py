"""``lyrebird log-summary`` (Stage 4)."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from design_doc import example_scenario_yaml
from synthetic.logs import circular_orbit, sample_times_ns, write_log

from link_lyrebird.cli.main import EXIT_INVALID_INPUT, EXIT_OK, main


@pytest.fixture
def scenario(tmp_path: Path) -> Path:
    folder = tmp_path / "summary scenario ü"
    (folder / "logs").mkdir(parents=True)
    write_log(
        folder / "logs" / "uav1.csv",
        circular_orbit(-30.0, 140.0, 1000.0, 800.0, 60.0),
        datetime(2026, 1, 1, tzinfo=UTC),
        sample_times_ns(500_000_000, 20_000_000, 101),
    )
    path = folder / "scenario.yaml"
    path.write_text(example_scenario_yaml(), encoding="utf-8")
    return path


@pytest.mark.e2e
@pytest.mark.req("CONV-11.2-01")
def test_summary_of_a_synthetic_log(scenario: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log = scenario.parent / "logs" / "uav1.csv"
    before = log.read_bytes()
    assert main(["log-summary", str(scenario), "uav1"]) == EXIT_OK
    result = json.loads(capsys.readouterr().out)
    assert log.read_bytes() == before
    assert result["source"]["sha256"] == hashlib.sha256(before).hexdigest()
    assert result["samples"] == 101
    assert result["samples_with_position"] == 101
    assert result["samples_with_attitude"] == 101
    # Samples from 0.5 s to 2.5 s after the epoch every 0.02 s.
    assert result["first_time_s"] == 0.5
    assert result["last_time_s"] == pytest.approx(2.5, abs=1e-12)
    assert result["median_interval_s"] == pytest.approx(0.02, abs=1e-12)
    assert result["provenance"]["time_base"] == "GPS"


@pytest.mark.unit
def test_summary_errors(scenario: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["log-summary", str(scenario), "gcs"]) == EXIT_INVALID_INPUT
    assert "fixed site" in capsys.readouterr().err
    (scenario.parent / "logs" / "uav1.csv").write_text("nonsense\n", encoding="utf-8")
    assert main(["log-summary", str(scenario), "uav1"]) == EXIT_INVALID_INPUT
    assert "cannot read log" in capsys.readouterr().err
    bad = scenario.parent / "bad.yaml"
    bad.write_text("schema_version: 7\n", encoding="utf-8")
    assert main(["log-summary", str(bad), "uav1"]) == EXIT_INVALID_INPUT
    assert "ScenarioVersionError" in capsys.readouterr().err
