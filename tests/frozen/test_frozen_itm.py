"""Stage 9 frozen checks: ITM and two-ray scenarios run from the built executable.

PLAN.md, Windows executable track: "An ITM scenario runs" (proves the ITM
native library is bundled and loads). A two-ray scenario is checked as well,
because two-ray is a new fast-rate term. Each runs in a folder whose path has
spaces and non-ASCII characters; the results file must equal the library's
byte for byte, and the ITM manifest must name the same library hash.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pipeline.test_pipeline_itm import _scenario as itm_scenario
from pipeline.test_pipeline_two_ray import AIRCRAFT
from pipeline.test_pipeline_two_ray import _scenario as two_ray_scenario

from link_lyrebird.pipeline import compute_run
from link_lyrebird.results import write_run
from link_lyrebird.scenario import load_scenario


def _run_both(frozen_exe: Path, folder: Path, path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    env = {"PATH": str(folder)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    result = subprocess.run(
        [str(frozen_exe), "run", str(path), "--out", str(folder / "frozen")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=folder,
        timeout=600,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    output = compute_run(load_scenario(path))
    write_run(
        folder / "unfrozen",
        output.table,
        output.manifest,
        tracks=output.tracks,
        measured=output.measured,
    )
    a = (folder / "frozen" / "results.parquet").read_bytes()
    b = (folder / "unfrozen" / "results.parquet").read_bytes()
    assert a == b
    fm = json.loads((folder / "frozen" / "manifest.json").read_text(encoding="utf-8"))
    um = json.loads((folder / "unfrozen" / "manifest.json").read_text(encoding="utf-8"))
    return fm, um


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-10.4-03")
def test_itm_scenario_runs_from_executable(
    frozen_exe: Path, tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    core_dependency("pyarrow")
    folder = tmp_path / "frozen itm ünï"
    folder.mkdir()
    fm, um = _run_both(frozen_exe, folder, itm_scenario(folder))
    impl = fm["links"][0]["propagation"]["primary"]["implementation"]
    assert impl == um["links"][0]["propagation"]["primary"]["implementation"]
    assert "NTIA/ITS ITM" in impl and "library sha256" in impl


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-10.4-05")
def test_two_ray_scenario_runs_from_executable(
    frozen_exe: Path, tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    core_dependency("pyarrow")
    folder = tmp_path / "frozen two-ray ünï"
    folder.mkdir()
    _run_both(frozen_exe, folder, two_ray_scenario(folder, AIRCRAFT))
