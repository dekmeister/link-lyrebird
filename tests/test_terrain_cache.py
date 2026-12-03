"""The profile cache: exact end points only (Stage 10; decision 0022)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from synthetic.terrain import ridge, write_geographic_dem

from link_lyrebird.ingest.dem import open_dem
from link_lyrebird.terrain import ProfileCache, Terrain

pytestmark = [pytest.mark.unit, pytest.mark.req("CONV-11.3-03")]

A = (math.radians(-30.01), math.radians(140.01))
B = (math.radians(-30.02), math.radians(140.05))


def _terrain(tmp_path: Path, max_points: int = 10**6) -> Terrain:
    path = write_geographic_dem(
        tmp_path / "dem.tif", ridge(140.03, 0.01, 300.0, 100.0),
        west_deg=140.0, north_deg=-30.0, step_deg=0.001, columns=60, rows=40,
    )  # fmt: skip
    return Terrain(open_dem(path, "WGS84_ellipsoid", "DTM", {}), None, 4 / 3,
                   ProfileCache(max_points))  # fmt: skip


def test_the_same_end_points_reuse_the_profile(tmp_path: Path) -> None:
    terrain = _terrain(tmp_path)
    first = terrain.profile(*A, *B)
    assert terrain.profile(*A, *B) is first and terrain.cache.hits == 1
    # A reused profile is shared, so it cannot be changed by whoever gets it.
    with pytest.raises(ValueError, match="read-only"):
        first.height_m[0] = 0.0


def test_any_difference_in_the_end_points_is_a_new_profile(tmp_path: Path) -> None:
    terrain = _terrain(tmp_path)
    first = terrain.profile(*A, *B)
    # One unit in the last place of a longitude (about 1e-9 m on the ground).
    nudged = terrain.profile(A[0], math.nextafter(A[1], 4.0), *B)
    swapped = terrain.profile(*B, *A)
    equal = terrain.profile(*A, *B, equal_spacing=True)
    assert terrain.cache.hits == 0
    assert nudged is not first and swapped is not first and equal is not first
    assert nudged.lon_rad[0] != first.lon_rad[0]  # computed at the point asked for


def test_the_cache_is_bounded_and_does_not_change_profiles(tmp_path: Path) -> None:
    one = _terrain(tmp_path, max_points=1)  # room for a single profile
    first = one.profile(*A, *B)
    one.profile(*B, *A)
    again = one.profile(*A, *B)
    assert one.cache.hits == 0 and again is not first
    assert one.cache.points == again.distance_m.size
    for name in ("distance_m", "lat_rad", "lon_rad", "terrain_m", "height_m", "building"):
        assert np.array_equal(getattr(first, name), getattr(again, name))
