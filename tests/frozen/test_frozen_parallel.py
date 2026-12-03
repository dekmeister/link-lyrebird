"""Stage 10 frozen check: worker processes work in the built executable.

A worker of a frozen program is the executable started again, which fails (or
starts the command over and over) unless the entry point handles it. A terrain
scenario with two links is run with ``--jobs 2`` by the executable and in one
process by the library; every result file must be byte-identical.
"""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pipeline.test_pipeline_parallel import _scenario

from link_lyrebird.pipeline import compute_run
from link_lyrebird.results import write_run
from link_lyrebird.scenario import load_scenario


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-11.3-02")
def test_parallel_run_from_executable_is_byte_identical(
    frozen_exe: Path, tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    core_dependency("pyarrow")
    folder = tmp_path / "frozen parallel ünï"
    folder.mkdir()
    path = _scenario(folder, True, "  gap_limit: 0.5 s\n  analysis_step: 1 s\n")
    env = {"PATH": str(folder)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    result = subprocess.run(
        [str(frozen_exe), "run", str(path), "--jobs", "2", "--out", str(folder / "frozen")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=folder,
        timeout=600,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    output = compute_run(load_scenario(path), jobs=1)
    write_run(
        folder / "unfrozen",
        output.table,
        output.manifest,
        tracks=output.tracks,
        measured=output.measured,
    )
    for name in ("results.parquet", "envelopes.parquet"):
        frozen = (folder / "frozen" / name).read_bytes()
        assert frozen == (folder / "unfrozen" / name).read_bytes()
