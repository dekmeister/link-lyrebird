"""Terrain tile encoding (PLAN.md Stage 12; decision 0024)."""

import math

import numpy as np
import pytest
from tiles.mesh_decoder import decode

from link_lyrebird.geometry.ellipsoid import WGS84
from link_lyrebird.geometry.frames import geodetic_to_ecef
from link_lyrebird.tiles.quantized_mesh import GRID, encode_tile, grid_positions_rad
from link_lyrebird.tiles.scheme import Bounds, covering, level_for, tile_bounds

BOUNDS = Bounds(140.0, -31.0, 141.0, -30.0)


def plane(lat_rad: np.ndarray, lon_rad: np.ndarray) -> np.ndarray:
    """Different slopes north and east, so a flipped or swapped axis changes the heights."""
    return 500.0 + 300.0 * (np.degrees(lat_rad) + 30.5) - 70.0 * (np.degrees(lon_rad) - 140.5)


@pytest.mark.unit
def test_tile_numbering_matches_the_published_examples() -> None:
    # README.md of the format, "The eight tiles at the next level".
    assert tile_bounds(0, 1, 0) == Bounds(0, -90, 180, 90)
    assert tile_bounds(1, 2, 0) == Bounds(0, -90, 90, 0)
    assert tile_bounds(1, 0, 1) == Bounds(-180, 0, -90, 90)


@pytest.mark.unit
def test_covering_takes_overlapping_tiles_only() -> None:
    # Level 3 tiles are 22.5 deg: columns from -180, rows from -90. 22.5 to 45 E is
    # column 9, 0 to 22.5 N is row 4; the neighbours only touch the box.
    box = covering(Bounds(22.5, 0.0, 45.0, 22.5), 3)
    assert (box.first_x, box.last_x, box.first_y, box.last_y) == (9, 9, 4, 4)
    assert covering(Bounds(22.5, 0.0, 45.0, 22.5), 0).count == 2


@pytest.mark.unit
def test_level_for_is_the_first_fine_enough() -> None:
    # 180 / 2^z / 64 <= 0.01 deg needs 2^z >= 281.25, so z = 9; exactly 2^8 gives z = 8.
    assert level_for(0.01, 64) == 9
    assert level_for(180 / 256 / 64, 64) == 8


@pytest.mark.construct
def test_decoded_tile_gives_the_plane_back() -> None:
    lat, lon = grid_positions_rad(BOUNDS)
    mesh = decode(encode_tile(BOUNDS, plane(lat, lon)))
    assert len(mesh.u) == GRID * GRID
    # Half a storage step of the 370 m range, plus float32 rounding of the two bounds.
    tolerance_m = 0.5 * (mesh.high_m - mesh.low_m) / 32767 + 1e-4
    for i in range(len(mesh.u)):
        at_lat = math.radians(-31.0 + mesh.v[i] / 32767)
        at_lon = math.radians(140.0 + mesh.u[i] / 32767)
        assert mesh.height_m(i) == pytest.approx(
            float(plane(np.float64(at_lat), np.float64(at_lon))), abs=tolerance_m
        )


@pytest.mark.construct
def test_triangles_face_up_and_tile_the_square_once() -> None:
    mesh = decode(encode_tile(BOUNDS, np.zeros((GRID, GRID))))
    total = 0
    for a, b, c in mesh.triangles:
        cross = (mesh.u[b] - mesh.u[a]) * (mesh.v[c] - mesh.v[a]) - (mesh.u[c] - mesh.u[a]) * (
            mesh.v[b] - mesh.v[a]
        )
        assert cross > 0  # anticlockwise with u east and v north
        total += cross
    assert total == 2 * 32767**2  # twice the area of the whole tile, so no gap or overlap
    for edge, values, want in (
        (mesh.west, mesh.u, 0),
        (mesh.south, mesh.v, 0),
        (mesh.east, mesh.u, 32767),
        (mesh.north, mesh.v, 32767),
    ):
        assert len(set(edge)) == GRID
        assert {values[i] for i in edge} == {want}


@pytest.mark.construct
def test_bounding_sphere_holds_every_vertex() -> None:
    lat, lon = grid_positions_rad(BOUNDS)
    height = plane(lat, lon)
    mesh = decode(encode_tile(BOUNDS, height))
    far = np.linalg.norm(geodetic_to_ecef(lat, lon, height) - np.array(mesh.sphere[:3]), axis=-1)
    assert far.max() <= mesh.sphere[3] + 1e-6  # float64 rounding at the Earth's radius


def hidden(point: np.ndarray, camera: np.ndarray) -> bool:
    """Whether the unit sphere blocks the segment from camera to point (both outside it)."""
    step = point - camera
    t = float(np.clip(-(camera @ step) / (step @ step), 0.0, 1.0))
    return float(np.linalg.norm(camera + t * step)) < 1.0


@pytest.mark.construct
def test_occlusion_point_hides_only_when_every_vertex_is_hidden() -> None:
    bounds = tile_bounds(4, 28, 5)
    lat, lon = grid_positions_rad(bounds)
    height = 1000.0 + 800.0 * np.sin(40 * lat) * np.cos(40 * lon)
    point = np.array(decode(encode_tile(bounds, height)).occlusion)
    axes = np.array([WGS84.a_m, WGS84.a_m, WGS84.b_m])
    vertices = (geodetic_to_ecef(lat, lon, height) / axes).reshape(-1, 3)[::16]
    rng = np.random.default_rng(12)
    directions = rng.normal(size=(400, 3))
    both = {True: 0, False: 0}
    for direction in directions / np.linalg.norm(directions, axis=1)[:, None]:
        camera = direction * 1.3
        occluded = hidden(point, camera)
        both[occluded] += 1
        if occluded:
            assert all(hidden(vertex, camera) for vertex in vertices)
    assert min(both.values()) > 20  # the test saw both cases


@pytest.mark.unit
def test_root_tiles_have_no_occlusion_point() -> None:
    for x in (0, 1):
        mesh = decode(encode_tile(tile_bounds(0, x, 0), np.zeros((GRID, GRID))))
        assert all(math.isnan(v) for v in mesh.occlusion)


@pytest.mark.unit
def test_missing_heights_are_refused() -> None:
    height = np.zeros((GRID, GRID))
    height[3, 4] = np.nan
    with pytest.raises(ValueError, match="finite"):
        encode_tile(BOUNDS, height)
