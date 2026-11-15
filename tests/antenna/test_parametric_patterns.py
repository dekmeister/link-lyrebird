"""Parametric patterns: isotropic and the ideal half-wave dipole (Stage 5; design doc 5.3).

Oracle for the dipole: its radiation intensity shape
U(theta) = [cos((pi/2) cos theta) / sin theta]^2 (thin dipole, sinusoidal
current; a standard closed-form result), normalised here by integrating U
numerically with scipy.integrate.quad:

    D(theta) = 4 pi U(theta) / (2 pi * integral_0^pi U sin theta dtheta)

The code under test uses the closed form 4 / Cin(2 pi) for the peak instead,
so the two routes are independent.
"""

import math

import numpy as np
import pytest
from scipy.integrate import quad

from link_lyrebird.antenna import (
    HALF_WAVE_DIPOLE_PEAK_DIRECTIVITY,
    GainQuantity,
    HalfWaveDipole,
    Isotropic,
    PatternFlag,
    PatternGrid,
    PatternInfo,
    Provenance,
)


def dipole_shape(theta: float) -> float:
    return (math.cos(0.5 * math.pi * math.cos(theta)) / math.sin(theta)) ** 2


def numerical_peak_directivity() -> float:
    integral, _ = quad(
        lambda t: dipole_shape(t) * math.sin(t), 1e-12, math.pi - 1e-12, epsabs=1e-14
    )
    return 2.0 / integral  # 4 pi U_max / (2 pi integral), U_max = 1


def expected_dipole_dbi(theta: float) -> float:
    return 10.0 * math.log10(numerical_peak_directivity() * dipole_shape(theta))


@pytest.mark.unit
@pytest.mark.req("CONV-5.3-03")
def test_dipole_peak_is_2_15_dbi_broadside() -> None:
    # PLAN.md Stage 5: "half-wave dipole peak gain is 2.15 dBi broadside".
    # 2.15 is printed to 0.01 dB, so the tolerance is half a unit in that place.
    peak = float(HalfWaveDipole().gain_dbi(math.pi / 2, 0.0))
    assert peak == pytest.approx(2.15, abs=0.005)
    # The closed-form peak agrees with the numerical integral (quad converges
    # to ~1e-14 relative; 1e-9 leaves room for the endpoints it skips).
    assert (
        pytest.approx(numerical_peak_directivity(), rel=1e-9) == HALF_WAVE_DIPOLE_PEAK_DIRECTIVITY
    )
    # Broadside is the maximum: any other theta is lower, at every phi.
    theta = np.radians(np.arange(1.0, 180.0, 1.0))
    for phi in (0.0, 1.0, 4.0):
        gains = HalfWaveDipole().gain_dbi(theta, phi)
        assert float(np.max(gains)) == pytest.approx(peak, abs=1e-12)
        assert int(np.argmax(gains)) == 89


@pytest.mark.unit
@pytest.mark.req("CONV-5.3-03")
def test_dipole_matches_closed_form_at_one_degree_steps() -> None:
    # PLAN.md Stage 5: "matches the closed-form expression at 1 degree steps
    # within 0.01 dB". The poles (theta 0 and 180) are nulls, checked separately.
    pattern = HalfWaveDipole()
    for theta_deg in range(1, 180):
        theta = math.radians(theta_deg)
        for phi_deg in (0, 90, 233):
            got = float(pattern.gain_dbi(theta, math.radians(phi_deg)))
            assert got == pytest.approx(expected_dipole_dbi(theta), abs=0.01), theta_deg


@pytest.mark.unit
@pytest.mark.req("CONV-5.3-03")
def test_dipole_nulls_on_its_axis_and_nan_passes_through() -> None:
    pattern = HalfWaveDipole()
    assert pattern.gain_dbi(0.0, 0.3) == -np.inf
    assert pattern.gain_dbi(math.pi, 1.2) == -np.inf
    assert np.isnan(pattern.gain_dbi(np.nan, 0.0))
    assert np.isnan(pattern.gain_dbi(1.0, np.nan))
    # Symmetric about the horizontal plane: theta and 180 - theta agree.
    for theta_deg in (10, 33, 71):
        a = float(pattern.gain_dbi(math.radians(theta_deg), 0.0))
        b = float(pattern.gain_dbi(math.radians(180 - theta_deg), 0.0))
        assert a == pytest.approx(b, abs=1e-12)


@pytest.mark.unit
@pytest.mark.req("CONV-5.3-03")
@pytest.mark.req("CONV-5.2-05")
def test_isotropic_and_parametric_metadata() -> None:
    iso = Isotropic()
    angles = np.radians(np.array([0.0, 45.0, 180.0]))
    assert np.array_equal(iso.gain_dbi(angles, angles), np.zeros(3))
    assert np.isnan(iso.gain_dbi(np.nan, 0.0))
    for pattern in (iso, HalfWaveDipole()):
        assert pattern.info.provenance is Provenance.PARAMETRIC
        assert pattern.info.quantity is GainQuantity.DIRECTIVITY
        assert pattern.info.frequency_hz is None and pattern.info.band is None
        # No band: valid at any frequency, so no out-of-band flag.
        assert pattern.flags(30e6) == frozenset()
        assert pattern.flags(4e9) == frozenset()


@pytest.mark.construct
@pytest.mark.req("CONV-5.2-03")
def test_dipole_on_a_5_degree_grid_is_within_the_interpolation_bound() -> None:
    """PLAN.md Stage 5: a dipole sampled to a 5 degree grid, then looked up off-grid.

    Bound: the dipole does not depend on phi, so bilinear lookup reduces to
    linear interpolation in theta. On a cell of width h, linear interpolation
    of a smooth f errs by at most h^2 / 8 * max |f''| over the cell (the
    standard remainder of linear interpolation). f'' is estimated from the
    closed form by central differences on a fine sub-grid of each cell, and
    inflated by 1 % for the finite-difference error.

    The two cells at the poles are excluded: the dipole is -inf dBi there and a
    grid holds only finite values, so the fixture stores a stated floor of
    -40 dBi at theta = 0 and 180 deg.
    """
    step = math.radians(5.0)
    theta_nodes = np.linspace(0.0, math.pi, 37)
    phi_nodes = np.radians(np.arange(0.0, 360.0, 5.0))
    column = np.array(
        [expected_dipole_dbi(t) if 0 < i < 36 else -40.0 for i, t in enumerate(theta_nodes)]
    )
    info = PatternInfo("dipole grid", GainQuantity.DIRECTIVITY, Provenance.PARAMETRIC, None, None)
    grid = PatternGrid(
        info, theta_nodes, phi_nodes, np.repeat(column[:, None], phi_nodes.size, axis=1)
    )
    assert PatternFlag.COARSE_GRID not in grid.flags(1e9)

    rng = np.random.default_rng(20261115)
    worst_ratio = 0.0
    for cell in range(1, 35):
        lo = theta_nodes[cell]
        fine = np.linspace(lo, lo + step, 201)
        hd = 1e-4
        f = np.array([expected_dipole_dbi(t) for t in fine])
        fp = np.array([expected_dipole_dbi(t + hd) for t in fine])
        fm = np.array([expected_dipole_dbi(t - hd) for t in fine])
        second = np.max(np.abs((fp - 2.0 * f + fm) / hd**2))
        bound = step**2 / 8.0 * second * 1.01
        theta = lo + step * rng.uniform(0.0, 1.0, 50)
        phi = rng.uniform(0.0, 2.0 * math.pi, 50)
        error = np.abs(
            grid.gain_dbi(theta, phi) - np.array([expected_dipole_dbi(t) for t in theta])
        )
        assert np.all(error <= bound), (math.degrees(lo), float(error.max()), bound)
        worst_ratio = max(worst_ratio, float(error.max() / bound))
    # The bound is not vacuous: somewhere the error uses a good part of it.
    assert worst_ratio > 0.3
