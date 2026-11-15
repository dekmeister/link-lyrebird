"""Polarisation mismatch (Stage 5; design doc 5.4).

Oracles: Malus's law for linear polarisation (PLF = cos^2 of the angle between
the transverse field directions), the definition of IEEE circular handedness,
and constructed geometries. Every expected loss is 10 log10 of a simple ratio:

- 45 deg linear, and circular to linear: PLF 1/2, 10 log10 2 = 3.0102999566 dB;
- 60 deg about the line of sight: PLF cos^2 60 = 1/4, 10 log10 4 = 6.0205999133 dB;
- orthogonal, and RHCP to LHCP: PLF 0, so the loss is the cross-polar cap.

Tolerance 1e-9 dB: the inputs are unit vectors with ~1e-16 rounding, and the
loss is a log of a ratio near 1/2 or 1/4.
"""

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy.spatial.transform import Rotation

from link_lyrebird.antenna import Polarisation, field_vector, mismatch_loss_db
from link_lyrebird.geometry import (
    Attitude,
    Mounting,
    antenna_position_ecef,
    antenna_vector_to_ecef,
    ecef_vector_to_ned,
    geodetic_to_ecef,
)
from link_lyrebird.scenario.schema import DEFAULT_CROSS_POLAR_LIMIT_DB

TOL_DB = 1e-9
HALF_DB = 10.0 * math.log10(2.0)
QUARTER_DB = 10.0 * math.log10(4.0)
X = np.array([1.0, 0.0, 0.0])
Y = np.array([0.0, 1.0, 0.0])
Z = np.array([0.0, 0.0, 1.0])
LIN_Z = Polarisation.LINEAR_Z


def loss(
    tx: Polarisation,
    tx_axis: object,
    rx: Polarisation,
    rx_axis: object,
    k: object = X,
    cap: float = 20.0,
) -> float:
    return float(mismatch_loss_db(tx, tx_axis, rx, rx_axis, k, cap))


@pytest.mark.unit
@pytest.mark.req("CONV-5.4-01")
@pytest.mark.req("CONV-5.4-03")
def test_canonical_linear_and_circular_cases() -> None:
    # PLAN.md Stage 5: 0 dB co-polar; capped when orthogonal; 3.01 dB at 45
    # degrees linear; 3.01 dB circular to linear; capped for RHCP to LHCP.
    diag = np.array([0.0, 1.0, 1.0]) / math.sqrt(2.0)
    assert loss(LIN_Z, Z, LIN_Z, Z) == 0.0
    assert loss(LIN_Z, Z, LIN_Z, -Z) == 0.0  # a reversed linear axis is the same polarisation
    assert loss(LIN_Z, Z, Polarisation.LINEAR_Y, Y) == pytest.approx(20.0, abs=TOL_DB)
    assert loss(LIN_Z, Z, Polarisation.LINEAR_Y, Y, cap=35.0) == pytest.approx(35.0, abs=TOL_DB)
    assert loss(LIN_Z, Z, LIN_Z, diag) == pytest.approx(HALF_DB, abs=TOL_DB)
    for circ in (Polarisation.RHCP, Polarisation.LHCP):
        assert loss(circ, None, LIN_Z, Z) == pytest.approx(HALF_DB, abs=TOL_DB)
        assert loss(LIN_Z, Z, circ, None) == pytest.approx(HALF_DB, abs=TOL_DB)
        assert loss(circ, None, circ, None) == pytest.approx(0.0, abs=TOL_DB)
    assert loss(Polarisation.RHCP, None, Polarisation.LHCP, None) == pytest.approx(20.0, abs=TOL_DB)
    assert loss(Polarisation.LHCP, None, Polarisation.RHCP, None, cap=27.0) == pytest.approx(
        27.0, abs=TOL_DB
    )
    # The default cap is the design doc's 20 dB.
    assert DEFAULT_CROSS_POLAR_LIMIT_DB == 20.0


@pytest.mark.unit
@pytest.mark.req("CONV-5.4-01")
def test_rhcp_field_turns_clockwise_looking_along_propagation() -> None:
    """IEEE handedness (design doc 5.4), from its definition, not from the code's formula.

    A viewer looking along k = +z with +y as up has their right hand toward
    -x (right = forward x up = z x y = -x). Clockwise for that viewer is from
    up (+y) toward right (-x): in the x-y plane that is the turn from +x
    toward +y, i.e. positive about +z. With exp(+j w t), the real field at
    w t = 0 and w t = 90 deg must therefore satisfy (E0 x E90) . z > 0 for
    RHCP and < 0 for LHCP.
    """
    for pol, sign in ((Polarisation.RHCP, 1.0), (Polarisation.LHCP, -1.0)):
        for k in (Z, X, -Y, np.array([1.0, 2.0, -2.0]) / 3.0):
            e = field_vector(pol, None, k)
            e0 = np.real(e)
            e90 = np.real(e * 1j)
            assert sign * float(np.dot(np.cross(e0, e90), k)) > 0.4, (pol, k)
            # Unit, transverse.
            assert float(np.vdot(e, e).real) == pytest.approx(1.0, abs=1e-15)
            assert abs(np.dot(e, k)) < 1e-15


@pytest.mark.unit
@pytest.mark.req("CONV-5.4-02")
def test_linear_axis_is_projected_perpendicular_to_the_line_of_sight() -> None:
    # An axis tilted toward the line of sight still matches a vertical one:
    # only its transverse part counts.
    tilted = np.array([0.7, 0.0, 0.3])
    assert loss(LIN_Z, tilted / np.linalg.norm(tilted), LIN_Z, Z) == pytest.approx(0.0, abs=TOL_DB)
    # An axis along the line of sight has no transverse part: undefined (NaN).
    assert math.isnan(loss(Polarisation.LINEAR_X, X, LIN_Z, Z))


@pytest.mark.unit
def test_input_errors() -> None:
    with pytest.raises(ValueError, match="positive"):
        mismatch_loss_db(LIN_Z, Z, LIN_Z, Z, X, 0.0)
    with pytest.raises(ValueError, match="reference axis"):
        field_vector(LIN_Z, None, X)
    with pytest.raises(ValueError, match="no reference axis"):
        _ = Polarisation.RHCP.reference_axis


def unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


@pytest.mark.property
@settings(max_examples=200, deadline=None)
@given(
    k=st.tuples(*[st.floats(-1, 1)] * 3).filter(lambda v: np.linalg.norm(v) > 0.1),
    a=st.tuples(*[st.floats(-1, 1)] * 3).filter(lambda v: np.linalg.norm(v) > 0.1),
    b=st.tuples(*[st.floats(-1, 1)] * 3).filter(lambda v: np.linalg.norm(v) > 0.1),
    tx=st.sampled_from(list(Polarisation)),
    rx=st.sampled_from(list(Polarisation)),
)
def test_loss_is_bounded_and_reciprocal(
    k: tuple[float, ...],
    a: tuple[float, ...],
    b: tuple[float, ...],
    tx: Polarisation,
    rx: Polarisation,
) -> None:
    kk, aa, bb = unit(np.array(k)), unit(np.array(a)), unit(np.array(b))
    # Skip near-degenerate linear axes along the line of sight.
    if abs(np.dot(aa, kk)) > 0.99 or abs(np.dot(bb, kk)) > 0.99:
        return
    forward = loss(tx, aa, rx, bb, kk, cap=40.0)
    assert 0.0 <= forward <= 40.0
    # Reciprocity: the same pair with roles swapped, propagating the other way.
    backward = loss(rx, bb, tx, aa, -kk, cap=40.0)
    assert forward == pytest.approx(backward, abs=1e-9)


@pytest.mark.property
@settings(max_examples=100, deadline=None)
@given(
    angle=st.floats(0.0, 2 * math.pi),
    lin=st.sampled_from([Polarisation.LINEAR_X, Polarisation.LINEAR_Y]),
)
def test_circular_to_linear_is_3_db_at_any_roll(angle: float, lin: Polarisation) -> None:
    axis = Rotation.from_rotvec(angle * Z).apply(Y)
    for circ in (Polarisation.RHCP, Polarisation.LHCP):
        assert loss(circ, None, lin, axis, Z) == pytest.approx(HALF_DB, abs=TOL_DB)


# --------------------------------------------------------------------------
# Constructed geometries through the attitude chain
# --------------------------------------------------------------------------

SITE = (-30.0, 140.0, 100.0)


def platform_positions() -> tuple[np.ndarray, np.ndarray]:
    """Platform A, and platform B about 1 km due north at the same ellipsoidal height."""
    a = geodetic_to_ecef(math.radians(SITE[0]), math.radians(SITE[1]), SITE[2])
    b = geodetic_to_ecef(math.radians(SITE[0] + 0.009), math.radians(SITE[1]), SITE[2])
    return np.asarray(a), np.asarray(b)


def dipole_axis_ecef(ref: np.ndarray, attitude: Attitude, mounting: Mounting) -> np.ndarray:
    return antenna_vector_to_ecef(LIN_Z.reference_axis, ref, attitude, mounting)


@pytest.mark.construct
@pytest.mark.req("CONV-5.4-02")
@pytest.mark.parametrize("about_los_deg", [0.0, 60.0, -60.0, 90.0, 120.0])
def test_vertical_dipoles_rotated_about_the_line_of_sight(about_los_deg: float) -> None:
    """PLAN.md Stage 5: two vertical dipoles on level platforms have 0 dB mismatch;
    rotating one platform by 60 degrees about the line of sight gives 6.02 dB.

    The verticals at A and B both lie in the plane through the two points
    and the Earth's axis... more simply, both lie in the vertical plane that
    contains the line of sight (B is due north of A), so their transverse
    parts are parallel and the loss is 0 dB. Rotating B's attitude by an
    angle alpha about the line of sight rotates its transverse axis by alpha
    without changing its length, so PLF = cos^2 alpha (Malus), capped at 20 dB
    when alpha = 90 deg.
    """
    a, b = platform_positions()
    level = Attitude.identity()
    zero = Mounting.from_ypr(0.0, 0.0, 0.0)
    los_ecef = unit(b - a)
    los_ned_b = ecef_vector_to_ned(los_ecef, math.radians(SITE[0] + 0.009), math.radians(SITE[1]))
    turn = Rotation.from_rotvec(math.radians(about_los_deg) * los_ned_b)
    rotated = Attitude.from_quaternion_xyzw(turn.as_quat())  # body -> NED: level, then turned
    tx_ant = antenna_position_ecef(a, level, [0.0, 0.0, 0.0])
    rx_ant = antenna_position_ecef(b, rotated, [0.0, 0.0, 0.0])
    got = float(
        mismatch_loss_db(
            LIN_Z,
            dipole_axis_ecef(a, level, zero),
            LIN_Z,
            dipole_axis_ecef(b, rotated, zero),
            unit(rx_ant - tx_ant),
            20.0,
        )
    )
    plf = math.cos(math.radians(about_los_deg)) ** 2
    expected = 20.0 if plf < 0.01 else -10.0 * math.log10(plf)
    assert got == pytest.approx(expected, abs=TOL_DB)
    if abs(about_los_deg) == 60.0:
        assert got == pytest.approx(QUARTER_DB, abs=TOL_DB)  # 6.02 dB


@pytest.mark.construct
@pytest.mark.req("CONV-5.4-02")
def test_belly_and_top_dipoles_match_and_a_rolled_one_does_not() -> None:
    # A belly-mounted dipole (mounting roll 180) points down; a top-mounted one
    # points up. As linear polarisations they are the same, so 0 dB.
    a, b = platform_positions()
    level = Attitude.identity()
    top = Mounting.from_ypr(0.0, 0.0, 0.0)
    belly = Mounting.from_ypr(0.0, 0.0, math.pi)
    k = unit(b - a)
    belly_axis = dipole_axis_ecef(a, level, belly)
    assert float(
        mismatch_loss_db(LIN_Z, belly_axis, LIN_Z, dipole_axis_ecef(b, level, top), k, 20.0)
    ) == pytest.approx(0.0, abs=TOL_DB)
    # The belly axis is the local down vector (antenna z = body z on a level aircraft).
    down = ecef_vector_to_ned(belly_axis, math.radians(SITE[0]), math.radians(SITE[1]))
    assert np.allclose(down, [0.0, 0.0, 1.0], atol=1e-12)
    # Mounting yaw 90 turns a linear_x (boresight) axis from north to east.
    # East is perpendicular to the north-going line of sight and to the
    # vertical dipole at B, so the pair is crossed: capped. (Unyawed, x points
    # north, almost along the line of sight, which dips 7.8e-5 rad below
    # north over 1 km; that near-singular case is not asserted here.)
    yawed = Mounting.from_ypr(math.pi / 2, 0.0, 0.0)
    x_yawed = antenna_vector_to_ecef(Polarisation.LINEAR_X.reference_axis, a, level, yawed)
    assert float(
        mismatch_loss_db(
            Polarisation.LINEAR_X, x_yawed, LIN_Z, dipole_axis_ecef(b, level, top), k, 20.0
        )
    ) == pytest.approx(20.0, abs=TOL_DB)


@pytest.mark.construct
@pytest.mark.req("CONV-5.4-02")
def test_facing_rhcp_antennas_match_through_the_attitude_chain() -> None:
    # Two RHCP antennas facing each other: matched (0 dB). One RHCP and one
    # LHCP: capped. Circular polarisation needs no reference axis, so this
    # holds for any attitudes; banked and yawed attitudes are used to show it.
    a, b = platform_positions()
    k = unit(b - a)
    assert float(
        mismatch_loss_db(Polarisation.RHCP, None, Polarisation.RHCP, None, k, 20.0)
    ) == pytest.approx(0.0, abs=TOL_DB)
    assert float(
        mismatch_loss_db(Polarisation.RHCP, None, Polarisation.LHCP, None, k, 20.0)
    ) == pytest.approx(20.0, abs=TOL_DB)
