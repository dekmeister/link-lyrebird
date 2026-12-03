"""Stage 8 frozen checks: terrain from the built executable.

PLAN.md, Windows executable track: "A terrain scenario reads a GeoTIFF DEM
and a GeoPackage (proves GDAL drivers and data are bundled)". The scenario of
tests/cli/test_cli_profile.py has a projected GeoTIFF DEM (EPSG:7854, so PROJ's
data is needed in the same process as both GDAL builds) and a GeoPackage of
buildings, in a folder whose path has spaces and non-ASCII characters.

- ``lyrebird profile`` from the executable prints the same JSON as the
  library, apart from the GDAL versions block, which must also match.
- ``lyrebird run`` of the P.528 + P.526 scenario writes the same results file
  as the library, byte for byte, and the manifests name the same GDAL builds.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from cli.test_cli_profile import PROFILE_ARGS, write_terrain_scenario

from link_lyrebird.cli.main import main
from link_lyrebird.pipeline import compute_run
from link_lyrebird.results import write_run
from link_lyrebird.scenario import load_scenario


def _env(folder: Path) -> dict[str, str]:
    env = {"PATH": str(folder)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    return env


def _exe(frozen_exe: Path, folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(frozen_exe), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_env(folder),
        cwd=folder,
        timeout=600,
        check=False,
    )


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-7.1-01")
def test_profile_from_executable_reads_geotiff_and_geopackage(
    frozen_exe: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "frozen terrain ünï"
    folder.mkdir()
    path = write_terrain_scenario(folder)
    args = ["profile", str(path), *PROFILE_ARGS, "--msl-datum=EGM96"]
    result = _exe(frozen_exe, folder, *args)
    assert result.returncode == 0, result.stderr
    frozen = json.loads(result.stdout)
    assert main(args) == 0
    unfrozen = json.loads(capsys.readouterr().out)
    assert frozen["profile"]["building_points"] > 0
    # Same machine, same maths and the same bundled GDAL: identical output.
    assert frozen == unfrozen


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
def test_terrain_scenario_runs_from_executable(
    frozen_exe: Path, tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    core_dependency("pyarrow")
    folder = tmp_path / "frozen terrain run ünï"
    folder.mkdir()
    path = write_terrain_scenario(folder)
    result = _exe(frozen_exe, folder, "run", str(path), "--out", str(folder / "frozen"))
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
    assert fm["terrain"]["gdal"] == um["terrain"]["gdal"]
    assert fm["terrain"]["buildings"]["features"] == 1
