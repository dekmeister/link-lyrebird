"""Lever arms and look angles (Stage 3; design doc sections 4.5 and 5.1).

Oracles: closed-form local unit vectors (north, east, down at a point, in
ECEF) and constructed geometries whose look direction is known. Each sign
convention has a twin case with the opposite sign that must give a
different answer.
"""

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy.spatial.transform import Rotation

from link_lyrebird.geometry.antenna_frame import antenna_position_ecef, look_angles
from link_lyrebird.geometry.attitude import Attitude, Mounting
from link_lyrebird.geometry.frames import ecef_to_geodetic, ecef_to_ned_matrix, geodetic_to_ecef


def local_unit_vectors(lat_deg: float, lon_deg: float) -> dict[str, np.ndarray]:
    """North, east and down unit vectors in ECEF at a point, by the closed form."""
    la, lo = math.radians(lat_deg), math.radians(lon_deg)
    north = np.array([-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la)])
    east = np.array([-math.sin(lo), math.cos(lo), 0.0])
    down = np.array([-math.cos(la) * math.cos(lo), -math.cos(la) * math.sin(lo), -math.sin(la)])
    return {"north": north, "east": east, "down": down, "up": -down}


def ypr(yaw: float, pitch: float, roll: float) -> Attitude:
    return Attitude.from_euler_ypr(math.radians(yaw), math.radians(pitch), math.radians(roll))


def mount(yaw: float, pitch: float, roll: float) -> Mounting:
    return Mounting.from_ypr(math.radians(yaw), math.radians(pitch), math.radians(roll))


SITES = [(0.0, 0.0), (-30.0, 140.0), (51.5, -0.1), (78.0, 15.0), (-89.0, -170.0)]
POSITION_TOL_M = 1e-6  # PLAN.md Stage 3
ANGLE_TOL_RAD = 1e-9  # unit vectors of ~1e-16 rounding over kilometre baselines


@pytest.mark.construct
@pytest.mark.req("CONV-4.5-01")
@pytest.mark.parametrize(("lat", "lon"), SITES)
@pytest.mark.parametrize(
    ("angles", "lever", "direction", "scale"),
    [
        # Level, heading north, antenna 1 m forward: 1 m north.
        ((0, 0, 0), (1, 0, 0), "north", 1.0),
        # Heading east: 1 m east. Heading west would give -east.
        ((90, 0, 0), (1, 0, 0), "east", 1.0),
        ((-90, 0, 0), (1, 0, 0), "east", -1.0),
        # Rolled 90 right, antenna 1 m out the right wing: 1 m below.
        ((0, 0, 90), (0, 1, 0), "down", 1.0),
        # Rolled 90 left: the right wing points up.
        ((0, 0, -90), (0, 1, 0), "up", 1.0),
        # Level, antenna 2 m below the reference point (body +z): 2 m down.
        ((37, 0, 0), (0, 0, 2), "down", 2.0),
    ],
)
def test_lever_arm_in_ecef(
    lat: float,
    lon: float,
    angles: tuple[float, float, float],
    lever: tuple[float, float, float],
    direction: str,
    scale: float,
) -> None:
    reference = geodetic_to_ecef(math.radians(lat), math.radians(lon), 1500.0)
    antenna = antenna_position_ecef(reference, ypr(*angles), lever)
    expected = scale * local_unit_vectors(lat, lon)[direction]
    np.testing.assert_allclose(antenna - reference, expected, atol=POSITION_TOL_M)


@pytest.mark.construct
@pytest.mark.req("CONV-4.5-01")
def test_lever_arm_with_pitch() -> None:
    # Nose up 30 degrees, antenna 1 m forward: cos30 north and sin30 up.
    reference = geodetic_to_ecef(math.radians(-30.0), math.radians(140.0), 300.0)
    antenna = antenna_position_ecef(reference, ypr(0, 30, 0), (1.0, 0.0, 0.0))
    v = local_unit_vectors(-30.0, 140.0)
    expected = math.cos(math.radians(30)) * v["north"] + 0.5 * v["up"]
    np.testing.assert_allclose(antenna - reference, expected, atol=POSITION_TOL_M)


def _station_below(lat: float, lon: float, height: float, depth: float) -> np.ndarray:
    return geodetic_to_ecef(math.radians(lat), math.radians(lon), height - depth)


@pytest.mark.construct
@pytest.mark.req("CONV-4.5-02")
@pytest.mark.req("CONV-5.1-03")
@pytest.mark.req("CONV-5.1-05")
@pytest.mark.parametrize(("lat", "lon"), SITES)
def test_belly_antenna_sees_the_ground_below_on_its_axis(lat: float, lon: float) -> None:
    aircraft = geodetic_to_ecef(math.radians(lat), math.radians(lon), 2000.0)
    station = _station_below(lat, lon, 2000.0, 1500.0)
    level = Attitude.identity()
    belly = look_angles(aircraft, station, aircraft, level, mount(0, 0, 180))
    assert float(belly.theta_rad) == pytest.approx(0.0, abs=ANGLE_TOL_RAD)
    np.testing.assert_allclose(belly.unit_antenna, [0.0, 0.0, 1.0], atol=ANGLE_TOL_RAD)
    # The same antenna top-mounted (zero mounting) sees it straight behind its axis.
    top = look_angles(aircraft, station, aircraft, level, mount(0, 0, 0))
    assert float(top.theta_rad) == pytest.approx(math.pi, abs=ANGLE_TOL_RAD)


@pytest.mark.construct
@pytest.mark.req("CONV-4.5-02")
@pytest.mark.req("CONV-5.1-02")
@pytest.mark.parametrize(("lat", "lon"), SITES)
@pytest.mark.parametrize("heading", [0.0, 125.0])
@pytest.mark.parametrize(("bank", "expected_phi_deg"), [(30.0, 90.0), (-30.0, 270.0)])
def test_bank_moves_theta_toward_the_lowered_wing(
    lat: float, lon: float, heading: float, bank: float, expected_phi_deg: float
) -> None:
    # Station directly below a belly antenna (mounting roll 180, whose frame is
    # the body frame: x forward, y right, z down). Banking right by 30 degrees
    # (right wing down) tilts the antenna axis away from the vertical by 30
    # degrees, and the ground below now appears toward the right wing:
    # theta = 30 degrees, phi = 90 degrees (+y). Banking left puts it toward the
    # left wing: phi = 270 degrees. The heading does not matter.
    aircraft = geodetic_to_ecef(math.radians(lat), math.radians(lon), 2000.0)
    station = _station_below(lat, lon, 2000.0, 1500.0)
    result = look_angles(aircraft, station, aircraft, ypr(heading, 0, bank), mount(0, 0, 180))
    assert math.degrees(float(result.theta_rad)) == pytest.approx(30.0, abs=1e-7)
    assert math.degrees(float(result.phi_rad)) == pytest.approx(expected_phi_deg, abs=1e-7)


@pytest.mark.construct
@pytest.mark.req("CONV-5.1-02")
@pytest.mark.req("CONV-5.1-05")
def test_side_looking_mounting_and_left_hand_y() -> None:
    # Aircraft heading north at (0, 0), target 1 km due east at the same height:
    # to the right of the aircraft. The chord dips by 1000 / (2 R) = 7.8e-5 rad
    # below the horizontal, hence the 1e-4 rad tolerance on angles near 90 deg.
    aircraft = geodetic_to_ecef(0.0, 0.0, 1000.0)
    lon_offset = 1000.0 / (6378137.0 + 1000.0)
    target = geodetic_to_ecef(0.0, lon_offset, 1000.0)
    level = Attitude.identity()
    # Zero mounting: x forward, y left, z up. The target is along -y: phi 270.
    zero = look_angles(aircraft, target, aircraft, level, mount(0, 0, 0))
    assert math.degrees(float(zero.phi_rad)) == pytest.approx(270.0, abs=1e-6)
    assert float(zero.theta_rad) == pytest.approx(math.pi / 2, abs=1e-4)
    # Mounting yaw 90: boresight to the right, so the target is near +x: phi 0.
    side = look_angles(aircraft, target, aircraft, level, mount(90, 0, 0))
    assert float(side.unit_antenna[0]) == pytest.approx(1.0, abs=1e-8)
    assert min(float(side.phi_rad), 2 * math.pi - float(side.phi_rad)) < 1e-6


@pytest.mark.unit
def test_coincident_points_have_no_look_angle() -> None:
    p = geodetic_to_ecef(0.2, 0.3, 100.0)
    result = look_angles(p, p, p, Attitude.identity(), mount(0, 0, 0))
    assert math.isnan(float(result.theta_rad)) and math.isnan(float(result.phi_rad))


@pytest.mark.unit
def test_vectorised_over_time_steps() -> None:
    n = 5
    lat = np.radians(np.linspace(-30.0, -29.0, n))
    reference = geodetic_to_ecef(lat, math.radians(140.0), 1000.0)
    attitude = Attitude.from_euler_ypr(np.radians(np.linspace(0, 90, n)), 0.0, 0.0)
    antennas = antenna_position_ecef(reference, attitude, (1.0, 0.0, 0.0))
    assert antennas.shape == (n, 3)
    station = geodetic_to_ecef(math.radians(-30.5), math.radians(140.0), 0.0)
    result = look_angles(antennas, station, reference, attitude, mount(0, 0, 180))
    assert result.theta_rad.shape == (n,)
    for i in range(n):
        single = look_angles(
            antennas[i],
            station,
            reference[i],
            Attitude.from_quaternion_xyzw(attitude.quaternion_xyzw()[i]),
            mount(0, 0, 180),
        )
        assert float(single.theta_rad) == pytest.approx(float(result.theta_rad[i]), abs=1e-15)


# --------------------------------------------------------------------------
# Frame independence
# --------------------------------------------------------------------------


def _scenario_look_angles(
    ref_a: np.ndarray, att_a: Attitude, ref_b: np.ndarray, att_b: Attitude
) -> tuple[float, float, float, float]:
    """Look angles both ways between two antennas with fixed lever arms and mountings."""
    lever_a, lever_b = (1.2, -0.4, 0.3), (-2.0, 0.5, -1.1)
    mount_a, mount_b = mount(10, -5, 180), mount(-35, 15, 0)
    ant_a = antenna_position_ecef(ref_a, att_a, lever_a)
    ant_b = antenna_position_ecef(ref_b, att_b, lever_b)
    a = look_angles(ant_a, ant_b, ref_a, att_a, mount_a)
    b = look_angles(ant_b, ant_a, ref_b, att_b, mount_b)
    return float(a.theta_rad), float(a.phi_rad), float(b.theta_rad), float(b.phi_rad)


def _angle_errors(x: tuple[float, ...], y: tuple[float, ...]) -> float:
    return max(abs(math.remainder(p - q, 2 * math.pi)) for p, q in zip(x, y, strict=True))


@pytest.mark.property
@pytest.mark.req("CONV-4.4-05")
@settings(max_examples=50, deadline=None)
@given(
    st.floats(min_value=-80.0, max_value=80.0),
    st.floats(min_value=-180.0, max_value=180.0),
    st.floats(min_value=-180.0, max_value=180.0),
)
def test_look_angles_do_not_depend_on_longitude(lat: float, lon: float, shift: float) -> None:
    # Moving every position by the same change of longitude, with the same
    # attitudes relative to local NED, is an exact symmetry of the ellipsoid
    # and of the NED definition.
    def at(lon_deg: float) -> tuple[float, float, float, float]:
        ref_a = geodetic_to_ecef(math.radians(lat), math.radians(lon_deg), 3000.0)
        ref_b = geodetic_to_ecef(math.radians(lat - 0.2), math.radians(lon_deg + 0.3), 50.0)
        return _scenario_look_angles(ref_a, ypr(40, 5, -20), ref_b, ypr(-100, 0, 2))

    assert _angle_errors(at(lon), at(lon + shift)) <= ANGLE_TOL_RAD


@pytest.mark.property
@pytest.mark.req("CONV-4.4-05")
@settings(max_examples=50, deadline=None)
@given(
    st.lists(st.floats(min_value=-1.0, max_value=1.0), min_size=4, max_size=4).filter(
        lambda q: math.sqrt(sum(c * c for c in q)) > 0.1
    )
)
def test_look_angles_are_unchanged_by_a_rigid_move(q: list[float]) -> None:
    # Move the whole scenario rigidly: rotate every ECEF position and every
    # body orientation by the same Earth-centred rotation Q, to any latitude and
    # longitude. The attitudes are re-expressed relative to the new local NED
    # (yaw, pitch and roll change), and the pipeline rebuilds NED at the new
    # positions. Look angles depend only on relative geometry, so they must not
    # change.
    move = Rotation.from_quat(q)

    def moved(ref: np.ndarray, att: Attitude) -> tuple[np.ndarray, Attitude]:
        lat, lon, _ = ecef_to_geodetic(ref)
        body_to_ecef = Rotation.from_matrix(ecef_to_ned_matrix(lat, lon).T) * att.rotation
        new_ref = move.apply(ref)
        new_lat, new_lon, _ = ecef_to_geodetic(new_ref)
        new_body_to_ned = Rotation.from_matrix(ecef_to_ned_matrix(new_lat, new_lon)) * (
            move * body_to_ecef
        )
        return new_ref, Attitude(new_body_to_ned)

    ref_a = geodetic_to_ecef(math.radians(-30.0), math.radians(140.0), 3000.0)
    ref_b = geodetic_to_ecef(math.radians(-30.4), math.radians(140.5), 20.0)
    att_a, att_b = ypr(40, 5, -20), ypr(-100, 0, 2)
    before = _scenario_look_angles(ref_a, att_a, ref_b, att_b)
    after = _scenario_look_angles(*moved(ref_a, att_a), *moved(ref_b, att_b))
    assert _angle_errors(before, after) <= ANGLE_TOL_RAD


@pytest.mark.construct
@pytest.mark.req("CONV-4.5-03")
def test_fixed_site_uses_the_same_chain(tmp_path: object) -> None:
    # The design doc example's ground station: mast antenna with lever arm
    # [0, 0, -12 m] on a level site. Body z is down, so the antenna is 12 m
    # above the reference point, along the local up vector.
    from pathlib import Path

    from design_doc import example_scenario_yaml

    from link_lyrebird.scenario import load_scenario_text

    scenario = load_scenario_text(example_scenario_yaml(), Path("/virtual/scenario.yaml"))
    gcs, mast = scenario.antenna("gcs/mast")
    assert gcs.position is not None and gcs.attitude_ypr_rad is not None
    reference = geodetic_to_ecef(gcs.position.lat_rad, gcs.position.lon_rad, 215.0)
    attitude = Attitude.from_euler_ypr(*gcs.attitude_ypr_rad)
    antenna = antenna_position_ecef(reference, attitude, mast.lever_arm_body_m)
    up = local_unit_vectors(-30.0, 140.0)["up"]
    np.testing.assert_allclose(antenna - reference, 12.0 * up, atol=POSITION_TOL_M)


@pytest.mark.construct
@pytest.mark.req("CONV-4.5-02")
@pytest.mark.req("CONV-4.4-05")
@pytest.mark.parametrize("heading", [0.0, 70.0, -150.0])
def test_far_target_direction_matches_azimuth_and_elevation(heading: float) -> None:
    # A level aircraft with a belly antenna (antenna frame = body frame) looks at
    # a ground point 250 km away. The direction in local NED at the aircraft is
    # given by the Stage 2 range/azimuth/elevation: (cos el cos az, cos el sin az,
    # -sin el). In body axes it is that vector turned by -heading about down.
    # Building NED anywhere but at the aircraft (for example at the target,
    # 2.2 degrees of arc away) moves the answer by far more than the tolerance.
    from link_lyrebird.geometry.frames import range_azimuth_elevation

    aircraft = geodetic_to_ecef(math.radians(-30.0), math.radians(140.0), 9000.0)
    target = geodetic_to_ecef(math.radians(-31.5), math.radians(141.8), 300.0)
    _, az, el = range_azimuth_elevation(aircraft, target)
    rel = float(az) - math.radians(heading)
    expected = np.array([math.cos(el) * math.cos(rel), math.cos(el) * math.sin(rel), -math.sin(el)])
    result = look_angles(aircraft, target, aircraft, ypr(heading, 0, 0), mount(0, 0, 180))
    np.testing.assert_allclose(result.unit_antenna, expected, atol=1e-12)
