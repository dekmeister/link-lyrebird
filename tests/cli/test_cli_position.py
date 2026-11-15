"""``lyrebird position`` (Stage 2)."""

import json
import math
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import australia_linear_grid, linear_undulation

from link_lyrebird.cli.main import EXIT_INVALID_INPUT, EXIT_OK, main
from link_lyrebird.geometry.ellipsoid import WGS84


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict[str, object], str]:
    code = main(["position", *args])
    out = capsys.readouterr()
    return code, (json.loads(out.out) if out.out else {}), out.err


@pytest.mark.unit
@pytest.mark.req("CONV-4-01")
def test_wgs84_ellipsoidal_position(capsys: pytest.CaptureFixture[str]) -> None:
    code, result, _ = run(
        capsys, "--lat=0deg", "--lon=90deg", "--height=100m", "--height-datum=WGS84_ellipsoid"
    )
    assert code == EXIT_OK
    # On the equator at 90 E the point is on +y at a + h (closed form).
    x, y, z = result["ecef_m"]  # type: ignore[misc]
    assert abs(x) < 1e-8 and abs(z) < 1e-8
    assert y == pytest.approx(WGS84.a_m + 100.0, abs=1e-8)
    assert result["input"] == {
        "crs": "EPSG:4326",
        "height_datum": "WGS84_ellipsoid",
        "lat": "0deg",
        "lon": "90deg",
        "height": "100m",
    }


@pytest.mark.unit
@pytest.mark.req("CONV-4.3-03")
def test_orthometric_position_with_grid(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    grid = australia_linear_grid(tmp_path / "grid folder ü" / "linear.gtx")
    code, result, _ = run(
        capsys,
        "--lat=-30.25deg",
        "--lon=140.5deg",
        "--height=215m",
        "--height-datum=AHD",
        f"--geoid-grid={grid}",
    )
    assert code == EXIT_OK
    wgs84 = result["wgs84"]
    assert isinstance(wgs84, dict)
    # h = H + N, N = -30.25/4 - 140.5/8 + 3 = -22.125 m.
    expected_n = float(linear_undulation(np.array(-30.25), np.array(140.5)))
    assert expected_n == -22.125
    assert wgs84["ellipsoidal_height_m"] == pytest.approx(215.0 - 22.125, abs=1e-9)
    assert wgs84["lat_deg"] == pytest.approx(-30.25, abs=1e-12)


@pytest.mark.unit
@pytest.mark.req("CONV-4.2-03")
def test_gda94_position_is_transformed(capsys: pytest.CaptureFixture[str]) -> None:
    code, result, _ = run(
        capsys,
        "--lat=-30deg",
        "--lon=140deg",
        "--height=215m",
        "--height-datum=ellipsoidal",
        "--crs=EPSG:4283",
    )
    assert code == EXIT_OK
    conversion = result["conversion"]
    assert isinstance(conversion, dict)
    assert str(conversion["operation"]).startswith("GDA94 to GDA2020")
    wgs84 = result["wgs84"]
    assert isinstance(wgs84, dict)
    assert not math.isclose(wgs84["lat_deg"], -30.0, abs_tol=1e-9)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            ["--lat=-30", "--lon=140deg", "--height=1m", "--height-datum=WGS84_ellipsoid"],
            "a unit is required",
        ),
        (
            ["--lat=-30deg", "--lon=140deg", "--height=1m", "--height-datum=AHD"],
            "needs a geoid grid",
        ),
        (
            [
                "--lat=-30deg",
                "--lon=140deg",
                "--height=1m",
                "--height-datum=ellipsoidal",
                "--crs=EPSG:4269",
            ],
            "no usable transformation",
        ),
    ],
)
def test_rejected_positions(
    capsys: pytest.CaptureFixture[str], args: list[str], message: str
) -> None:
    code, _, err = run(capsys, *args)
    assert code == EXIT_INVALID_INPUT
    assert message in err


@pytest.mark.unit
@pytest.mark.req("CONV-4.5-01")
@pytest.mark.req("CONV-4.5-03")
def test_antenna_at_a_lever_arm(capsys: pytest.CaptureFixture[str]) -> None:
    # The design doc example mast: level site, lever arm [0, 0, -12 m] (body z
    # is down), so the antenna is 12 m above the reference point. At (0, 0) the
    # local up vector is +x in ECEF, so x grows by exactly 12 m.
    code, result, _ = run(
        capsys,
        "--lat=0deg",
        "--lon=0deg",
        "--height=215m",
        "--height-datum=WGS84_ellipsoid",
        "--attitude-ypr=0deg,0deg,0deg",
        "--lever-arm=0m,0m,-12m",
    )
    assert code == EXIT_OK
    antenna = result["antenna"]
    assert isinstance(antenna, dict)
    x, y, z = antenna["ecef_m"]
    assert x == pytest.approx(WGS84.a_m + 227.0, abs=1e-6)
    assert abs(y) < 1e-6 and abs(z) < 1e-6
    assert antenna["wgs84"]["ellipsoidal_height_m"] == pytest.approx(227.0, abs=1e-6)
    # Heading east (yaw 90), antenna 3 m forward: 3 m east, which is +y at (0, 0).
    code, result, _ = run(
        capsys,
        "--lat=0deg",
        "--lon=0deg",
        "--height=0m",
        "--height-datum=WGS84_ellipsoid",
        "--attitude-ypr=90deg,0deg,0deg",
        "--lever-arm=3m,0m,0m",
    )
    antenna = result["antenna"]
    assert isinstance(antenna, dict)
    assert antenna["ecef_m"][1] == pytest.approx(3.0, abs=1e-6)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--lever-arm=0m,0m,1m"], "used together"),
        (["--attitude-ypr=0deg,0deg", "--lever-arm=0m,0m,1m"], "three comma-separated values"),
        (["--attitude-ypr=0deg,0deg,0deg", "--lever-arm=0m,0m,1"], "a unit is required"),
    ],
)
def test_lever_arm_errors(
    capsys: pytest.CaptureFixture[str], extra: list[str], message: str
) -> None:
    base = ["--lat=0deg", "--lon=0deg", "--height=0m", "--height-datum=WGS84_ellipsoid"]
    code, _, err = run(capsys, *base, *extra)
    assert code == EXIT_INVALID_INPUT
    assert message in err
