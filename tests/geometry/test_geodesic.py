"""Geodesics against the GeographicLib test set (Stage 2; design doc section 4.1).

Source: C. F. F. Karney, "Test set for geodesics" (2010), DOI
10.5281/zenodo.32156, file GeodTest-short.dat.gz (a 1/50 sample of
GeodTest.dat), from https://sourceforge.net/projects/geographiclib/files/testdata/.
Each line: lat1 lon1 azi1 lat2 lon2 azi2 s12 a12 m12 S12 (degrees and metres),
on WGS 84; azi2 is the forward azimuth at point 2. The values are exact or
accurate to 1e-18 degree and 0.1 pm (GeographicLib documentation).

The short file keeps the order of the full set, in blocks of 1000 except the
first (2000 random lines). Block boundaries were confirmed from the file: the
"short" block starts at line 3001 with s12 = 76 m, the "nearly antipodal"
block at line 2001.

Subsets and tolerances (PLAN.md: 1e-6 m and 1e-9 degree):

- Distance from the inverse problem: every line, 1e-6 m.
- Azimuths from the inverse problem: the random, nearly antipodal, one end
  near a pole, nearly meridional and nearly equatorial blocks, 1e-9 degree.
  Excluded: short lines (an endpoint held in float64 radians is uncertain by
  about 1.4e-9 m, which over the shortest line, 5.8 m, is 1.4e-8 degree of
  azimuth); both ends near opposite poles, and lines between or near
  vertices, where the inverse azimuth is ill-conditioned (measured
  disagreement up to 4e-4 degree for vertex lines, where many azimuths give
  nearly the same distance).
- Direct problem (end point and azimuth from start, azimuth and distance):
  every block except both ends near opposite poles, 1e-9 degree.
"""

import functools
import gzip
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from link_lyrebird.geometry.geodesic import geodesic_direct, geodesic_inverse, geodesic_points

SOURCE = "https://sourceforge.net/projects/geographiclib/files/testdata/GeodTest-short.dat.gz"
BLOCKS = {
    "random": slice(0, 2000),
    "nearly antipodal": slice(2000, 3000),
    "short": slice(3000, 4000),
    "one end near a pole": slice(4000, 5000),
    "both ends near opposite poles": slice(5000, 6000),
    "nearly meridional": slice(6000, 7000),
    "nearly equatorial": slice(7000, 8000),
    "between vertices": slice(8000, 9000),
    "ending near vertices": slice(9000, 10000),
}
INVERSE_AZIMUTH_BLOCKS = [
    "random",
    "nearly antipodal",
    "one end near a pole",
    "nearly meridional",
    "nearly equatorial",
]
DIRECT_BLOCKS = [name for name in BLOCKS if name != "both ends near opposite poles"]
DISTANCE_TOL_M = 1e-6
ANGLE_TOL_DEG = 1e-9


@functools.cache
def _load(path: Path) -> np.ndarray:
    with gzip.open(path, "rt", encoding="ascii") as handle:
        rows = np.loadtxt(handle)
    assert rows.shape == (10000, 10)
    return rows


@pytest.fixture
def geodtest(reference_data: Any) -> np.ndarray:
    return _load(reference_data.path("geographiclib/GeodTest-short.dat.gz", SOURCE))


def _angle_error_deg(a_rad: np.ndarray, b_deg: np.ndarray) -> np.ndarray:
    return np.abs(np.degrees(np.angle(np.exp(1j * (a_rad - np.radians(b_deg))))))


@pytest.mark.reference
@pytest.mark.req("CONV-4.1-03")
def test_inverse_distance_every_line(geodtest: np.ndarray) -> None:
    lat1, lon1, _, lat2, lon2, _, s12 = geodtest[:, :7].T
    result = geodesic_inverse(*(np.radians(v) for v in (lat1, lon1, lat2, lon2)))
    assert np.abs(result.distance_m - s12).max() <= DISTANCE_TOL_M


@pytest.mark.reference
@pytest.mark.req("CONV-4.1-03")
@pytest.mark.parametrize("block", INVERSE_AZIMUTH_BLOCKS)
def test_inverse_azimuths(geodtest: np.ndarray, block: str) -> None:
    lat1, lon1, azi1, lat2, lon2, azi2, _ = geodtest[BLOCKS[block], :7].T
    result = geodesic_inverse(*(np.radians(v) for v in (lat1, lon1, lat2, lon2)))
    assert _angle_error_deg(result.azimuth1_rad, azi1).max() <= ANGLE_TOL_DEG
    assert _angle_error_deg(result.azimuth2_rad, azi2).max() <= ANGLE_TOL_DEG


@pytest.mark.reference
@pytest.mark.req("CONV-4.1-03")
@pytest.mark.parametrize("block", DIRECT_BLOCKS)
def test_direct_problem(geodtest: np.ndarray, block: str) -> None:
    lat1, lon1, azi1, lat2, lon2, azi2, s12 = geodtest[BLOCKS[block], :7].T
    lat, lon, azimuth2 = geodesic_direct(np.radians(lat1), np.radians(lon1), np.radians(azi1), s12)
    assert np.abs(np.degrees(lat) - lat2).max() <= ANGLE_TOL_DEG
    assert _angle_error_deg(lon, lon2).max() <= ANGLE_TOL_DEG
    assert _angle_error_deg(azimuth2, azi2).max() <= ANGLE_TOL_DEG


@pytest.mark.unit
def test_points_along_a_geodesic() -> None:
    lat1, lon1 = math.radians(-30.0), math.radians(140.0)
    lat2, lon2 = math.radians(-31.0), math.radians(141.5)
    lat, lon, distance = geodesic_points(lat1, lon1, lat2, lon2, 11)
    assert (lat[0], lon[0], lat[-1], lon[-1]) == (lat1, lon1, lat2, lon2)
    total = geodesic_inverse(lat1, lon1, lat2, lon2)
    # Every point lies on the geodesic: from the start, the azimuth is the
    # start azimuth and the distance is the cumulative spacing.
    from_start = geodesic_inverse(lat1, lon1, lat[1:], lon[1:])
    np.testing.assert_allclose(from_start.distance_m, distance[1:], atol=1e-6)
    np.testing.assert_allclose(from_start.azimuth1_rad, total.azimuth1_rad, atol=1e-12)
    np.testing.assert_allclose(np.diff(distance), float(total.distance_m) / 10, rtol=1e-12)
    two = geodesic_points(lat1, lon1, lat2, lon2, 2)
    assert len(two[0]) == 2
    with pytest.raises(ValueError, match="at least 2 points"):
        geodesic_points(lat1, lon1, lat2, lon2, 1)


@pytest.mark.unit
def test_azimuth_convention_by_hand() -> None:
    # Due north along a meridian: azimuth 0 at both ends; due east along the
    # equator: 90 degrees (pi/2) at both ends; the reverse, -90 degrees.
    north = geodesic_inverse(0.0, 0.0, 0.1, 0.0)
    assert float(north.azimuth1_rad) == pytest.approx(0.0, abs=1e-15)
    assert float(north.azimuth2_rad) == pytest.approx(0.0, abs=1e-15)
    east = geodesic_inverse(0.0, 0.0, 0.0, 0.1)
    assert float(east.azimuth1_rad) == pytest.approx(math.pi / 2, abs=1e-15)
    west = geodesic_inverse(0.0, 0.1, 0.0, 0.0)
    assert float(west.azimuth2_rad) == pytest.approx(-math.pi / 2, abs=1e-15)
