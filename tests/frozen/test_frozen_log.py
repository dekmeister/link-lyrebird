"""Stage 4 frozen check: a CSV log is read from the built executable.

Stage 4 adds a file format (the generic CSV log). ``lyrebird log-summary``
reads a synthetic log through the adapter from the executable, in a folder
whose path has spaces and non-ASCII characters, and must report the same
hash, sample count and times as the unfrozen library.
"""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from design_doc import example_scenario_yaml
from synthetic.logs import coordinated_turn, sample_times_ns, write_log

from link_lyrebird.ingest import ingest_platform
from link_lyrebird.scenario import load_scenario


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-11.2-01")
def test_log_summary_from_executable(frozen_exe: Path, tmp_path: Path) -> None:
    folder = tmp_path / "frozen log ünï"
    (folder / "logs").mkdir(parents=True)
    write_log(
        folder / "logs" / "uav1.csv",
        coordinated_turn(-30.0, 140.0, 1200.0, 1500.0, 70.0),
        datetime(2026, 1, 1, tzinfo=UTC),
        sample_times_ns(0, 10_000_000, 300),
    )
    scenario = folder / "scenario.yaml"
    scenario.write_text(example_scenario_yaml(), encoding="utf-8")
    env = {"PATH": str(folder)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    result = subprocess.run(
        [str(frozen_exe), "log-summary", str(scenario), "uav1"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=folder,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    frozen = json.loads(result.stdout)
    unfrozen = ingest_platform(load_scenario(scenario), "uav1")
    assert frozen["source"]["sha256"] == unfrozen.source.sha256
    assert frozen["samples"] == len(unfrozen) == 300
    assert frozen["first_time_s"] == float(unfrozen.time_s[0])
    assert frozen["last_time_s"] == float(unfrozen.time_s[-1])
