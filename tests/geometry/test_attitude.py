"""Attitude quaternions and Euler conversion (Stage 3; design doc section 4.4).

Expected quaternions are worked by hand: a rotation by angle a about unit
axis n is q = (n sin(a/2), cos(a/2)) in (x, y, z, w) order, and the 3-2-1
sequence is q = qz(yaw) * qy(pitch) * qx(roll) with the Hamilton product
written out below (not SciPy's). Quaternions q and -q are the same rotation,
so comparisons use the form with w >= 0.
"""

import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from link_lyrebird.geometry.attitude import Attitude, Mounting


def hamilton(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    """Hamilton product p * q of quaternions in (x, y, z, w) order."""
    px, py, pz, pw = p
    qx, qy, qz, qw = q
    return np.array(
        [
            pw * qx + px * qw + py * qz - pz * qy,
            pw * qy - px * qz + py * qw + pz * qx,
            pw * qz + px * qy - py * qx + pz * qw,
            pw * qw - px * qx - py * qy - pz * qz,
        ]
    )


def axis_angle(axis: str, angle_deg: float) -> np.ndarray:
    half = math.radians(angle_deg) / 2
    v = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis]
    return np.array(
        [v[0] * math.sin(half), v[1] * math.sin(half), v[2] * math.sin(half), math.cos(half)]
    )


def canonical(q: np.ndarray) -> np.ndarray:
    return q if q[3] >= 0 else -q


def ypr(yaw: float, pitch: float, roll: float) -> Attitude:
    return Attitude.from_euler_ypr(math.radians(yaw), math.radians(pitch), math.radians(roll))


S30, C30 = 0.5, math.sqrt(3) / 2
S45 = C45 = math.sqrt(0.5)
# Results are products of a few sines and cosines: a few units in the last place.
TOL = 1e-15


@pytest.mark.unit
@pytest.mark.req("CONV-4.4-01")
@pytest.mark.req("CONV-4.4-02")
@pytest.mark.parametrize(
    ("angles", "expected"),
    [
        ((90, 0, 0), axis_angle("z", 90)),  # (0, 0, sin 45, cos 45)
        ((0, 30, 0), axis_angle("y", 30)),  # (0, sin 15, 0, cos 15)
        ((0, 0, 45), axis_angle("x", 45)),  # (sin 22.5, 0, 0, cos 22.5)
        (
            (90, 30, 45),
            hamilton(hamilton(axis_angle("z", 90), axis_angle("y", 30)), axis_angle("x", 45)),
        ),
    ],
)
def test_euler_to_quaternion_hand_cases(
    angles: tuple[float, float, float], expected: np.ndarray
) -> None:
    q = ypr(*angles).quaternion_xyzw()
    np.testing.assert_allclose(q, canonical(expected), atol=TOL)


@pytest.mark.unit
@pytest.mark.req("CONV-4.4-02")
@pytest.mark.parametrize(
    ("angles", "body", "ned"),
    [
        # Pure yaw 90 (heading east): the nose points east.
        ((90, 0, 0), (1, 0, 0), (0, 1, 0)),
        # Yaw -90 (heading west): the nose points west. A flipped yaw sign fails.
        ((-90, 0, 0), (1, 0, 0), (0, -1, 0)),
        # Pure pitch 30 nose up: the nose points north and up (up is -down).
        ((0, 30, 0), (1, 0, 0), (C30, 0, -S30)),
        ((0, -30, 0), (1, 0, 0), (C30, 0, S30)),
        # Pure roll 45 right wing down: the right wing points east and down.
        ((0, 0, 45), (0, 1, 0), (0, C45, S45)),
        ((0, 0, -45), (0, 1, 0), (0, C45, -S45)),
        # The roof (body -z) of a level aircraft points up.
        ((0, 0, 0), (0, 0, -1), (0, 0, -1)),
        # Combined yaw 90, pitch 30, roll 45: R = Rz(90) Ry(30) Rx(45).
        # Nose: Ry(30)(1,0,0) = (cos30, 0, -sin30); Rz(90)(x,y,z) = (-y, x, z)
        # gives (0, cos30, -sin30): heading east, 30 degrees up.
        ((90, 30, 45), (1, 0, 0), (0, C30, -S30)),
        # Right wing: Rx(45)(0,1,0) = (0, c45, s45); Ry(30) gives
        # (sin30 s45, c45, cos30 s45); Rz(90) gives (-c45, sin30 s45, cos30 s45).
        ((90, 30, 45), (0, 1, 0), (-C45, S30 * S45, C30 * S45)),
    ],
)
def test_body_axes_in_ned_by_hand(
    angles: tuple[float, float, float], body: tuple[float, ...], ned: tuple[float, ...]
) -> None:
    attitude = ypr(*angles)
    np.testing.assert_allclose(attitude.body_to_ned(body), ned, atol=TOL)
    np.testing.assert_allclose(attitude.ned_to_body(ned), body, atol=TOL)


@pytest.mark.unit
def test_euler_round_trip_and_matrix() -> None:
    attitude = ypr(-120.0, 12.5, -33.0)
    yaw, pitch, roll = attitude.euler_ypr()
    assert [math.degrees(float(v)) for v in (yaw, pitch, roll)] == pytest.approx(
        [-120.0, 12.5, -33.0], abs=1e-12
    )
    m = attitude.matrix()
    np.testing.assert_allclose(m @ m.T, np.eye(3), atol=TOL)
    assert np.linalg.det(m) == pytest.approx(1.0, abs=TOL)
    assert len(attitude) == 1
    assert len(Attitude.from_euler_ypr(np.zeros(4), 0.0, 0.0)) == 4


@pytest.mark.unit
def test_quaternion_input() -> None:
    # A non-unit quaternion is normalised; w >= 0 form is returned.
    a = Attitude.from_quaternion_xyzw([0.0, 0.0, -2.0, -2.0])
    np.testing.assert_allclose(a.quaternion_xyzw(), [0.0, 0.0, S45, S45], atol=TOL)
    np.testing.assert_allclose(Attitude.identity().quaternion_xyzw(), [0, 0, 0, 1])
    with pytest.raises(ValueError, match="non-zero"):
        Attitude.from_quaternion_xyzw([0.0, 0.0, 0.0, 0.0])
    with pytest.raises(ValueError, match="finite"):
        Attitude.from_quaternion_xyzw([math.nan, 0.0, 0.0, 1.0])


unit_quaternions = st.lists(
    st.floats(min_value=-1.0, max_value=1.0), min_size=4, max_size=4
).filter(lambda q: math.sqrt(sum(c * c for c in q)) > 0.1)
vectors = st.lists(st.floats(min_value=-1e3, max_value=1e3), min_size=3, max_size=3)


@pytest.mark.property
@pytest.mark.req("CONV-4.4-01")
@given(unit_quaternions, unit_quaternions, vectors)
def test_composition_inverse_and_norm(qa: list[float], qb: list[float], v: list[float]) -> None:
    a = Attitude.from_quaternion_xyzw(qa)
    b = Attitude.from_quaternion_xyzw(qb)
    vec = np.array(v)
    scale = max(1.0, float(np.linalg.norm(vec)))
    # Composition: applying a then b equals the composed rotation.
    np.testing.assert_allclose(
        a.then(b).body_to_ned(vec), b.body_to_ned(a.body_to_ned(vec)), atol=1e-12 * scale
    )
    # Inverse undoes the rotation.
    np.testing.assert_allclose(a.inverse().body_to_ned(a.body_to_ned(vec)), vec, atol=1e-12 * scale)
    np.testing.assert_allclose(a.ned_to_body(a.body_to_ned(vec)), vec, atol=1e-12 * scale)
    # Rotations preserve length.
    assert float(np.linalg.norm(a.body_to_ned(vec))) == pytest.approx(
        float(np.linalg.norm(vec)), abs=1e-12 * scale
    )
    q = a.quaternion_xyzw()
    assert float(np.linalg.norm(q)) == pytest.approx(1.0, abs=1e-15)
    assert q[3] >= 0.0


@pytest.mark.property
@given(
    st.floats(min_value=-179.0, max_value=179.0),
    st.floats(min_value=-89.0, max_value=89.0),
    st.floats(min_value=-179.0, max_value=179.0),
)
def test_euler_round_trip_away_from_gimbal_lock(yaw: float, pitch: float, roll: float) -> None:
    out = [math.degrees(float(v)) for v in ypr(yaw, pitch, roll).euler_ypr()]
    assert out == pytest.approx([yaw, pitch, roll], abs=1e-9)


@pytest.mark.unit
@pytest.mark.req("CONV-5.1-03")
@pytest.mark.req("CONV-5.1-05")
@pytest.mark.parametrize(
    ("mounting", "antenna_axis", "body"),
    [
        # Zero mounting: antenna x forward, y left, z up (body -z).
        ((0, 0, 0), (1, 0, 0), (1, 0, 0)),
        ((0, 0, 0), (0, 1, 0), (0, -1, 0)),
        ((0, 0, 0), (0, 0, 1), (0, 0, -1)),
        # Roll 180 (belly mounted): antenna z down, y right: the body frame itself.
        ((0, 0, 180), (0, 0, 1), (0, 0, 1)),
        ((0, 0, 180), (0, 1, 0), (0, 1, 0)),
        # Yaw 90: boresight toward the right wing; z still up.
        ((90, 0, 0), (1, 0, 0), (0, 1, 0)),
        ((90, 0, 0), (0, 0, 1), (0, 0, -1)),
        # Yaw -90: boresight toward the left wing. A flipped sign fails.
        ((-90, 0, 0), (1, 0, 0), (0, -1, 0)),
        # Pitch 20 (tilted up): boresight forward and up (body -z).
        ((0, 20, 0), (1, 0, 0), (math.cos(math.radians(20)), 0, -math.sin(math.radians(20)))),
    ],
)
def test_mounting_convention(
    mounting: tuple[float, float, float], antenna_axis: tuple[float, ...], body: tuple[float, ...]
) -> None:
    m = Mounting.from_ypr(*(math.radians(v) for v in mounting))
    np.testing.assert_allclose(m.to_body(antenna_axis), body, atol=TOL)
    np.testing.assert_allclose(m.to_antenna(body), antenna_axis, atol=TOL)
    # The antenna frame is right-handed: x cross y = z.
    x, y, z = (m.to_body(e) for e in np.eye(3))
    np.testing.assert_allclose(np.cross(x, y), z, atol=TOL)


@pytest.mark.unit
@pytest.mark.req("CONV-5.1-05")
def test_combined_mounting_axes_by_hand() -> None:
    # With yaw, pitch and roll all non-zero the mounting is not a half-turn, so
    # an inverted mounting cannot pass (pure yaw or pure pitch mountings are
    # their own inverse once the 180-degree turn is applied).
    # R(ypr) = Rz(psi) Ry(theta) Rx(phi) has columns
    #   c1 = (cpsi ctheta, spsi ctheta, -stheta)
    #   c2 = (cpsi stheta sphi - spsi cphi, spsi stheta sphi + cpsi cphi, ctheta sphi)
    #   c3 = (cpsi stheta cphi + spsi sphi, spsi stheta cphi - cpsi sphi, ctheta cphi)
    # and the antenna axes in body are R(ypr) Rx(180) e_i = (c1, -c2, -c3).
    psi, theta, phi = (math.radians(v) for v in (30.0, 20.0, 10.0))
    cps, sps, cth, sth, cph, sph = (
        math.cos(psi), math.sin(psi), math.cos(theta), math.sin(theta), math.cos(phi), math.sin(phi)
    )  # fmt: skip
    c1 = np.array([cps * cth, sps * cth, -sth])
    c2 = np.array([cps * sth * sph - sps * cph, sps * sth * sph + cps * cph, cth * sph])
    c3 = np.array([cps * sth * cph + sps * sph, sps * sth * cph - cps * sph, cth * cph])
    m = Mounting.from_ypr(psi, theta, phi)
    np.testing.assert_allclose(m.to_body((1, 0, 0)), c1, atol=TOL)
    np.testing.assert_allclose(m.to_body((0, 1, 0)), -c2, atol=TOL)
    np.testing.assert_allclose(m.to_body((0, 0, 1)), -c3, atol=TOL)
    # The same columns are the body axes of an attitude with these angles.
    a = Attitude.from_euler_ypr(psi, theta, phi)
    np.testing.assert_allclose(a.matrix(), np.stack([c1, c2, c3], axis=1), atol=TOL)
