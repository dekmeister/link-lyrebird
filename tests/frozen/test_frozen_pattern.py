"""Stage 5 frozen check: a pattern file is read from the built executable.

Stage 5 adds a file format (lyrebird pattern CSV). ``lyrebird pattern`` reads a
synthetic asymmetric pattern from the executable, in a folder whose path has
spaces and non-ASCII characters, and must report the same hash and gains as
the unfrozen library.
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest
from synthetic.patterns import lobe, write_grid_3d, write_two_cut

from link_lyrebird.ingest.patterns import read_pattern_file


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-5-02")
@pytest.mark.parametrize("kind", ["grid-3d", "two-cut"])
def test_pattern_from_executable(frozen_exe: Path, tmp_path: Path, kind: str) -> None:
    folder = tmp_path / "frozen pattern ünï"
    folder.mkdir()
    path = folder / "pattern.csv"
    if kind == "grid-3d":
        write_grid_3d(path, lobe(30.0, 120.0))
    else:
        write_two_cut(path, lobe(60.0, 0.0))
    env = {"PATH": str(folder)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    angles = [(30.0, 120.0), (61.3, 47.9), (175.0, 10.0)]
    args = [str(frozen_exe), "pattern", str(path), "--frequency=1.35GHz"]
    for theta, phi in angles:
        args += [f"--theta={theta}deg", f"--phi={phi}deg"]
    result = subprocess.run(
        args,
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
    grid = read_pattern_file(path)
    assert frozen["sha256"] == grid.info.sha256
    expected = grid.gain_dbi(
        [math.radians(t) for t, _ in angles], [math.radians(p) for _, p in angles]
    )
    # Same machine, same maths: identical to the last bit (JSON floats round-trip).
    assert [entry["gain_dbi"] for entry in frozen["lookups"]] == [float(g) for g in expected]
