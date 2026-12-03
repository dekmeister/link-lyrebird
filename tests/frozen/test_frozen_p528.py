"""Stage 7 frozen check: a P.528 scenario runs from the built executable.

PLAN.md: "A P.528 scenario runs (proves the native propagation library
loads)". The executable runs a P.528 scenario in a folder whose path has
spaces and non-ASCII characters; its results file must equal the library's
byte for byte, and its manifest must name the same library hash.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pipeline.test_pipeline_p528 import scenario

from link_lyrebird.pipeline import compute_run
from link_lyrebird.results import write_run
from link_lyrebird.scenario import load_scenario


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-10.4-02")
def test_p528_scenario_runs_from_executable(
    frozen_exe: Path, tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    core_dependency("pyarrow")
    folder = tmp_path / "frozen p528 ünï"
    folder.mkdir()
    path = scenario(folder)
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
    impl = fm["links"][0]["propagation"]["primary"]["implementation"]
    assert impl == um["links"][0]["propagation"]["primary"]["implementation"]
    assert "library sha256" in impl
