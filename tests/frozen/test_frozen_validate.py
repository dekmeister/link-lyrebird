"""Stage 1 frozen check (PLAN.md, "Windows executable track").

``lyrebird validate`` from the built executable accepts the example scenario
and rejects a broken one, with the scenario in a folder whose path contains
spaces and non-ASCII characters, and with no Python on PATH.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from design_doc import example_scenario_yaml


def _run(exe: Path, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {"PATH": str(cwd)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    return subprocess.run(
        [str(exe), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=cwd,
        timeout=120,
        check=False,
    )


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-03")
@pytest.mark.req("CONV-9.1-01")
def test_validate_accepts_example_and_rejects_broken(frozen_exe: Path, tmp_path: Path) -> None:
    folder = tmp_path / "frozen scenario ünï"
    folder.mkdir()
    good = folder / "example flight.yaml"
    good.write_text(example_scenario_yaml(), encoding="utf-8")
    broken_text = example_scenario_yaml().replace("bandwidth: 500 kHz", "bandwidth: 500")
    broken = folder / "broken.yaml"
    broken.write_text(broken_text, encoding="utf-8")

    result = _run(frozen_exe, ["validate", str(good)], folder)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("valid: ")
    assert "scenario 'example-flight'" in result.stdout

    result = _run(frozen_exe, ["validate", str(broken)], folder)
    assert result.returncode == 1, result.stdout
    line = broken_text[: broken_text.index("bandwidth: 500")].count("\n") + 1
    assert f":{line}: platforms[0].antennas[0].radio.bandwidth: a unit is required" in result.stderr
