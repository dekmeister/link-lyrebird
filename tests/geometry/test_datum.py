"""Horizontal and vertical datums (Stage 2; design doc sections 4.2, 4.3; decision 0007).

Geoid oracles: synthetic GTX grids whose values are a linear function of
latitude and longitude, which bilinear interpolation reproduces exactly, so
h = H + N is known in closed form; and, for a real grid, the GeographicLib
geoid test set (see test_egm96_grid_matches_harmonic_synthesis).
"""

import gzip
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import australia_linear_grid, linear_undulation, write_gtx

from link_lyrebird.geometry.datum import (
    DatumError,
    GeoidGrid,
    is_equivalent_frame,
    position_converter,
    resolve_horizontal,
)


@pytest.fixture
def grid_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "geoid grids ünï"
    folder.mkdir()
    return folder


@pytest.mark.unit
@pytest.mark.req("CONV-2-07")
def test_proj_network_is_off_even_if_the_environment_asks() -> None:
    # PROJ downloads grids itself (through libcurl, not Python sockets), so the
    # offline guard cannot see it; the module must switch it off on import.
    code = "import pyproj, link_lyrebird.geometry.datum;print(pyproj.network.is_network_enabled())"
    env = {**os.environ, "PROJ_NETWORK": "ON"}
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True
    )
    assert result.stdout.strip() == "False"


@pytest.mark.unit
@pytest.mark.req("CONV-4.2-02")
@pytest.mark.parametrize("code", ["EPSG:4326", "EPSG:4979", "EPSG:7844", "EPSG:7843", "EPSG:7912"])
def test_equivalent_frames_pass_through_unchanged(code: str) -> None:
    transform = resolve_horizontal(code)
    assert transform.is_identity
    assert is_equivalent_frame(code)
    lat, lon, h = transform.transform(-0.5, 2.4, 123.456)
    assert (float(lat), float(lon), float(h)) == (-0.5, 2.4, 123.456)


@pytest.mark.unit
@pytest.mark.req("CONV-4.2-03")
@pytest.mark.req("CONV-4.2-01")
@pytest.mark.req("CONV-4.2-05")
def test_gda94_is_transformed_not_passed_through() -> None:
    transform = resolve_horizontal("EPSG:4283")
    assert not transform.is_identity
    assert not is_equivalent_frame("EPSG:4283")
    # PROJ's GDA94 -> WGS 84 operations are null with 3 m accuracy; the rule
    # chooses the 1 cm GDA94 -> GDA2020 Helmert transformation instead.
    assert transform.target_name == "GDA2020"
    assert transform.operation.startswith("GDA94 to GDA2020")
    assert transform.accuracy_m is not None and transform.accuracy_m < 1.0
    lat0, lon0 = math.radians(-30.0), math.radians(140.0)
    lat, lon, _ = transform.transform(lat0, lon0, 0.0)
    # Design doc 4.2: GDA94 differs from WGS 84 "by more than a metre". The
    # horizontal shift is measured on the ellipsoid with local radii.
    from link_lyrebird.geometry.ellipsoid import WGS84

    north = (float(lat) - lat0) * WGS84.meridian_radius_m(lat0)
    east = (float(lon) - lon0) * WGS84.prime_vertical_radius_m(lat0) * math.cos(lat0)
    assert math.hypot(north, east) > 1.0


@pytest.mark.unit
@pytest.mark.req("CONV-4.2-05")
@pytest.mark.parametrize(
    ("code", "message"),
    [
        # NAD83 and ETRS89: PROJ's transformations to these frames are null,
        # time-dependent or no better than 1 m, so they are refused.
        ("EPSG:4269", "no usable transformation"),
        ("EPSG:4258", "no usable transformation"),
        ("EPSG:28354", "not geographic"),  # GDA94 / MGA zone 54 (projected)
        ("EPSG:4978", "not geographic"),  # WGS 84 geocentric
        ("EPSG:9518", "includes a vertical datum"),  # WGS 84 + EGM2008 height (compound)
        ("EPSG:999999", "unknown CRS"),
        ("not a crs", "unknown CRS"),
    ],
)
def test_unusable_crs_is_rejected(code: str, message: str) -> None:
    with pytest.raises(DatumError, match=message):
        resolve_horizontal(code)


@pytest.mark.unit
@pytest.mark.req("CONV-4.3-03")
def test_constant_grid_adds_its_undulation(grid_dir: Path) -> None:
    grid = GeoidGrid(
        write_gtx(grid_dir / "ten metres.gtx", -40.0, 130.0, 1.0, 21, 21, lambda la, lo: 10.0),
        "TEN",
    )
    # h = H + N with N = 10 m everywhere: exact (10 is exact in float32).
    h = grid.orthometric_to_ellipsoidal(math.radians(-30.25), math.radians(140.5), 215.0)
    assert float(h) == 225.0


@pytest.mark.unit
@pytest.mark.req("CONV-4.3-03")
@pytest.mark.req("CONV-4.3-05")
def test_linear_grid_gives_closed_form_heights(grid_dir: Path) -> None:
    grid = GeoidGrid(australia_linear_grid(grid_dir / "linear.gtx"), "LIN")
    lat_deg = np.array([-30.25, -44.9, -9.1, -27.123, -35.0])
    lon_deg = np.array([140.5, 108.2, 155.9, 133.77, 149.0])
    big_h = np.array([215.0, 0.0, 1000.0, -20.0, 600.0])
    lat, lon = np.radians(lat_deg), np.radians(lon_deg)
    expected_n = linear_undulation(lat_deg, lon_deg)
    # Bilinear interpolation of a linear function is exact; PROJ evaluates it in
    # float64, so only rounding remains.
    np.testing.assert_allclose(grid.undulation_m(lat, lon), expected_n, atol=1e-9)
    h = grid.orthometric_to_ellipsoidal(lat, lon, big_h)
    np.testing.assert_allclose(h, big_h + expected_n, atol=1e-9)
    # The sign is the design doc's h = H + N: at (-35, 149) N = -8.75 - 18.625 + 3
    # = -24.375 m, so the ellipsoidal height is lower than the orthometric one.
    assert expected_n[-1] == -24.375
    assert h[-1] == pytest.approx(600.0 - 24.375, abs=1e-9)
    # H is recovered with the same grid.
    np.testing.assert_allclose(grid.ellipsoidal_to_orthometric(lat, lon, h), big_h, atol=1e-9)


@pytest.mark.unit
def test_grid_errors(grid_dir: Path) -> None:
    grid = GeoidGrid(australia_linear_grid(grid_dir / "linear.gtx"), "LIN")
    with pytest.raises(DatumError, match="outside geoid grid"):
        grid.undulation_m(math.radians(10.0), math.radians(140.0))
    with pytest.raises(DatumError, match="not found"):
        GeoidGrid(grid_dir / "missing.gtx", "X").undulation_m(0.0, 0.0)
    junk = grid_dir / "junk.gtx"
    junk.write_bytes(b"not a grid")
    with pytest.raises(DatumError, match="cannot open geoid grid"):
        GeoidGrid(junk, "X").undulation_m(0.0, 0.0)
    with pytest.raises(DatumError, match="double quote"):
        GeoidGrid(grid_dir / 'a"b.gtx', "X").undulation_m(0.0, 0.0)


@pytest.mark.unit
@pytest.mark.req("CONV-4.3-06")
@pytest.mark.req("CONV-4.3-02")
def test_position_converter_rules(grid_dir: Path) -> None:
    grids = {"AHD": australia_linear_grid(grid_dir / "linear.gtx")}
    lat, lon = math.radians(-30.0), math.radians(140.0)
    # Ellipsoidal WGS 84: unchanged.
    c = position_converter("EPSG:4326", "WGS84_ellipsoid", grids)
    assert [float(v) for v in c.convert(lat, lon, 215.0)] == [lat, lon, 215.0]
    # Orthometric in WGS 84: h = H + N, with N from the grid (-7.5 - 17.5 + 3 = -22 m).
    c = position_converter("EPSG:4326", "AHD", grids)
    assert float(c.convert(lat, lon, 215.0)[2]) == pytest.approx(215.0 - 22.0, abs=1e-9)
    assert c.describe()["geoid_grid"] == str(grids["AHD"])
    # Orthometric in GDA94: transformed horizontally, then h = H + N at the new position.
    c = position_converter("EPSG:4283", "AHD", grids)
    lat2, lon2, h2 = c.convert(lat, lon, 215.0)
    assert (float(lat2), float(lon2)) != (lat, lon)
    n = linear_undulation(np.degrees(lat2), np.degrees(lon2))
    assert float(h2) == pytest.approx(215.0 + float(n), abs=1e-9)
    # Ellipsoidal in GDA94: the Helmert transformation also moves the height.
    c = position_converter("EPSG:4283", "ellipsoidal", grids)
    assert float(c.convert(lat, lon, 215.0)[2]) != 215.0
    assert c.describe()["operation"] == c.horizontal.operation
    # WGS84_ellipsoid with a non-equivalent CRS is contradictory.
    with pytest.raises(DatumError, match="use 'ellipsoidal'"):
        position_converter("EPSG:4283", "WGS84_ellipsoid", grids)
    # An orthometric datum without a grid has no default.
    with pytest.raises(DatumError, match="needs a geoid grid"):
        position_converter("EPSG:4326", "EGM2008", grids)


GEOID_SOURCE = "https://sourceforge.net/projects/geographiclib/files/testdata/GeoidHeights.dat.gz"
EGM96_GRID_SOURCE = "https://cdn.proj.org/us_nga_egm96_15.tif (PROJ-data; NGA EGM96 15' grid)"
# GeographicLib documentation, "Geoid height" page, table "Interpolation and
# quantization errors for geoid heights", row egm96-15 (EGM96, 15' grid),
# bilinear: maximum 1.152 m, RMS 40 mm, with respect to the NGA harmonic
# synthesis. Those figures include a 3 mm quantization that the PROJ float32
# grid does not have, so they bound this grid's error too.
EGM96_15_BILINEAR_MAX_M = 1.152
EGM96_15_BILINEAR_RMS_M = 0.040


@pytest.mark.reference
@pytest.mark.req("CONV-4.3-03")
def test_egm96_grid_matches_harmonic_synthesis(
    reference_data: object, capsys: pytest.CaptureFixture[str]
) -> None:
    # Reference: C. F. F. Karney, GeoidHeights.dat (GeographicLib test data):
    # 500 000 random points with EGM96 heights from NGA's harmonic synthesis
    # program, accurate to 1 micrometre; columns lat lon EGM84 EGM96 EGM2008.
    heights = reference_data.path("geographiclib/GeoidHeights.dat.gz", GEOID_SOURCE)  # type: ignore[attr-defined]
    grid_path = reference_data.path("geoid/us_nga_egm96_15.tif", EGM96_GRID_SOURCE)  # type: ignore[attr-defined]
    with gzip.open(heights, "rt", encoding="ascii") as handle:
        rows = np.loadtxt(handle, usecols=(0, 1, 3))
    assert rows.shape == (500_000, 3)
    grid = GeoidGrid(grid_path, "EGM96")
    error = grid.undulation_m(np.radians(rows[:, 0]), np.radians(rows[:, 1])) - rows[:, 2]
    rms = float(np.sqrt(np.mean(error**2)))
    largest = float(np.abs(error).max())
    with capsys.disabled():
        print(f"\n  EGM96 15' bilinear vs harmonic: max {largest:.4f} m, RMS {rms * 1000:.2f} mm")
    assert largest <= EGM96_15_BILINEAR_MAX_M
    assert rms <= EGM96_15_BILINEAR_RMS_M
