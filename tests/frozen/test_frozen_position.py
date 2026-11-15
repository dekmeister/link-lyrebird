"""Stage 2 frozen check (PLAN.md, "Windows executable track").

A datum transformation (GDA94 to GDA2020, which needs PROJ's database) and a
geoid conversion (which needs PROJ's grid reader) succeed from the built
executable, and give the same numbers as the unfrozen library on this
machine. The geoid grid is a synthetic GTX file in a folder whose path has
spaces and non-ASCII characters, so no third-party data is involved.
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import australia_linear_grid, linear_undulation

from link_lyrebird.geometry.datum import position_converter


def _env(cwd: Path) -> dict[str, str]:
    env = {"PATH": str(cwd)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    return env


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-4.2-03")
@pytest.mark.req("CONV-4.3-03")
def test_datum_transformation_and_geoid_conversion(frozen_exe: Path, tmp_path: Path) -> None:
    folder = tmp_path / "frozen geoid ünï"
    grid = australia_linear_grid(folder / "linear grid.gtx")
    args = ["--lat=-30.25deg", "--lon=140.5deg", "--height=215m", "--height-datum=AHD"]
    result = subprocess.run(
        [str(frozen_exe), "position", *args, "--crs=EPSG:4283", f"--geoid-grid={grid}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_env(folder),
        cwd=folder,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    frozen = json.loads(result.stdout)
    assert frozen["conversion"]["operation"].startswith("GDA94 to GDA2020")

    # Same machine, same build: the unfrozen library gives the same numbers.
    converter = position_converter("EPSG:4283", "AHD", {"AHD": grid})
    lat, lon, h = converter.convert(math.radians(-30.25), math.radians(140.5), 215.0)
    assert frozen["wgs84"]["lat_deg"] == math.degrees(float(lat))
    assert frozen["wgs84"]["lon_deg"] == math.degrees(float(lon))
    assert frozen["wgs84"]["ellipsoidal_height_m"] == float(h)
    # And the geoid step is h = H + N at the transformed position (closed form).
    n = float(linear_undulation(np.degrees(lat), np.degrees(lon)))
    assert frozen["wgs84"]["ellipsoidal_height_m"] == pytest.approx(215.0 + n, abs=1e-9)
