"""Stage 3 frozen check: SciPy's rotations work from the executable.

Stage 3 adds SciPy, a native library. ``lyrebird position`` with an attitude
and a lever arm runs the Stage 3 chain (quaternion from yaw, pitch and roll,
lever arm to ECEF) from the built executable, and must give the same numbers
as the unfrozen library on this machine.
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

from link_lyrebird.geometry.antenna_frame import antenna_position_ecef
from link_lyrebird.geometry.attitude import Attitude
from link_lyrebird.geometry.frames import geodetic_to_ecef


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-06")
@pytest.mark.req("CONV-4.5-01")
def test_lever_arm_from_executable(frozen_exe: Path, tmp_path: Path) -> None:
    env = {"PATH": str(tmp_path)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    args = [
        "position",
        "--lat=-30deg",
        "--lon=140deg",
        "--height=1500m",
        "--height-datum=WGS84_ellipsoid",
        "--attitude-ypr=125deg,4deg,-30deg",
        "--lever-arm=1.2m,-0.4m,0.3m",
    ]
    result = subprocess.run(
        [str(frozen_exe), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=tmp_path,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    frozen = json.loads(result.stdout)["antenna"]
    reference = geodetic_to_ecef(math.radians(-30.0), math.radians(140.0), 1500.0)
    attitude = Attitude.from_euler_ypr(*(math.radians(v) for v in (125.0, 4.0, -30.0)))
    expected = antenna_position_ecef(reference, attitude, (1.2, -0.4, 0.3))
    assert frozen["ecef_m"] == [float(v) for v in expected]
    assert frozen["attitude_quaternion_xyzw"] == [float(v) for v in attitude.quaternion_xyzw()]
