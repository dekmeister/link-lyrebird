"""Stage 6 frozen check: lyrebird run from the executable matches the unfrozen run.

PLAN.md: "lyrebird.exe run matches the unfrozen run on the same machine byte
for byte". The example scenario is run by the executable and by the library,
in folders whose paths have spaces and non-ASCII characters; the results
files must be identical, and the manifests equal apart from the run time.
This also proves pyarrow (a native library) is bundled.
"""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from link_lyrebird.pipeline import compute_run
from link_lyrebird.results import write_run
from link_lyrebird.scenario import load_scenario

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "free-space"


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-2-05")
def test_run_from_executable_is_byte_identical(
    frozen_exe: Path, tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    core_dependency("pyarrow")
    folder = tmp_path / "frozen run ünï"
    shutil.copytree(EXAMPLE, folder)
    scenario = folder / "scenario.yaml"
    env = {"PATH": str(folder)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    result = subprocess.run(
        [str(frozen_exe), "run", str(scenario), "--out", str(folder / "frozen")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=folder,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    output = compute_run(load_scenario(scenario))
    write_run(
        folder / "unfrozen",
        output.table,
        output.manifest,
        tracks=output.tracks,
        measured=output.measured,
        patterns=output.patterns,
        buildings=output.buildings,
    )
    frozen = (folder / "frozen" / "results.parquet").read_bytes()
    unfrozen = (folder / "unfrozen" / "results.parquet").read_bytes()
    assert frozen == unfrozen
    a = json.loads((folder / "frozen" / "manifest.json").read_text(encoding="utf-8"))
    b = json.loads((folder / "unfrozen" / "manifest.json").read_text(encoding="utf-8"))
    del a["run_time_utc"], b["run_time_utc"]
    assert a == b
