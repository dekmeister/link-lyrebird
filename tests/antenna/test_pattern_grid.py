"""Pattern grid storage and bilinear lookup (Stage 5; design doc 5.2).

Oracles: bilinear interpolation reproduces any function of the form
a + b theta + c phi + d theta phi exactly inside a cell, and returns the
stored value at every node. Flags follow from the declared metadata.
"""

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from link_lyrebird.antenna import (
    COARSE_GRID_LIMIT_RAD,
    Band,
    GainQuantity,
    PatternError,
    PatternFlag,
    PatternGrid,
    PatternInfo,
    Provenance,
)

INFO = PatternInfo(
    name="test grid",
    quantity=GainQuantity.GAIN,
    provenance=Provenance.DATASHEET,
    frequency_hz=1.35e9,
    band=Band(1.3e9, 1.4e9),
)


def axes(step_deg: float) -> tuple[np.ndarray, np.ndarray]:
    theta = np.radians(np.arange(0.0, 180.0 + step_deg / 2, step_deg))
    phi = np.radians(np.arange(0.0, 360.0 - step_deg / 2, step_deg))
    return theta, phi


def plane_grid(step_deg: float = 10.0) -> PatternGrid:
    """Grid of g = 3 + 2 theta - 0.5 phi + 0.25 theta phi, with poles flattened.

    The function depends on phi at the poles, so rows 0 and -1 are set
    constant (bilinear exactness is checked away from the pole cells).
    """
    theta, phi = axes(step_deg)
    tt, pp = np.meshgrid(theta, phi, indexing="ij")
    g = 3.0 + 2.0 * tt - 0.5 * pp + 0.25 * tt * pp
    g[0, :] = 1.0
    g[-1, :] = 1.0
    return PatternGrid(INFO, theta, phi, g)


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-01")
@pytest.mark.req("CONV-5.2-03")
def test_lookup_returns_node_values_and_is_exact_for_bilinear_functions() -> None:
    grid = plane_grid()
    # At nodes: the stored value exactly.
    i, j = 7, 11
    assert grid.gain_dbi(grid.theta_rad[i], grid.phi_rad[j]) == grid.gain_dbi_grid[i, j]
    # Inside cells away from the poles and the phi wrap: exact for the bilinear function.
    rng = np.random.default_rng(5)
    theta = rng.uniform(math.radians(10.0), math.radians(170.0), 500)
    phi = rng.uniform(0.0, math.radians(350.0), 500)
    expected = 3.0 + 2.0 * theta - 0.5 * phi + 0.25 * theta * phi
    # 1e-12 dB: rounding of a few multiply-adds on values of order 10.
    assert np.allclose(grid.gain_dbi(theta, phi), expected, rtol=0.0, atol=1e-12)


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-03")
def test_phi_wraps_between_the_last_column_and_the_first() -> None:
    theta, phi = axes(10.0)
    g = np.zeros((theta.size, phi.size))
    g[9, 0] = 4.0  # theta 90, phi 0
    g[9, -1] = 2.0  # theta 90, phi 350
    grid = PatternGrid(INFO, theta, phi, g)
    # Midway between phi 350 and phi 360 = 0: the mean of the two columns.
    assert grid.gain_dbi(math.pi / 2, math.radians(355.0)) == pytest.approx(3.0, abs=1e-12)
    # The same direction written as -5 deg or 715 deg.
    assert grid.gain_dbi(math.pi / 2, math.radians(-5.0)) == pytest.approx(3.0, abs=1e-12)
    assert grid.gain_dbi(math.pi / 2, math.radians(715.0)) == pytest.approx(3.0, abs=1e-12)
    # A swapped interpolation direction would give 2.5 or 3.5 at a quarter step.
    assert grid.gain_dbi(math.pi / 2, math.radians(357.5)) == pytest.approx(3.5, abs=1e-12)


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-03")
def test_theta_and_phi_are_not_swapped() -> None:
    theta, phi = axes(10.0)
    g = np.zeros((theta.size, phi.size))
    g[3, 9] = 6.0  # theta 30, phi 90
    grid = PatternGrid(INFO, theta, phi, g)
    assert grid.gain_dbi(math.radians(30.0), math.radians(90.0)) == 6.0
    assert grid.gain_dbi(math.radians(90.0), math.radians(30.0)) == 0.0


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-03")
def test_coarse_grid_flag_is_raised_above_the_limit_only() -> None:
    assert pytest.approx(math.radians(5.0)) == COARSE_GRID_LIMIT_RAD
    for step, coarse in ((5.0, False), (2.5, False), (6.0, True), (10.0, True)):
        theta, phi = axes(step)
        grid = PatternGrid(INFO, theta, phi, np.zeros((theta.size, phi.size)))
        assert grid.coarse is coarse
        assert (PatternFlag.COARSE_GRID in grid.flags(1.35e9)) is coarse


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-04")
def test_lookup_outside_the_declared_band_raises_the_flag() -> None:
    # PLAN.md Stage 5: "lookup outside the pattern's declared band raises the warning flag".
    theta, phi = axes(5.0)
    grid = PatternGrid(INFO, theta, phi, np.zeros((theta.size, phi.size)))
    assert grid.flags(1.35e9) == frozenset()
    assert grid.flags(1.3e9) == frozenset()  # band edges are inside
    assert grid.flags(1.4e9) == frozenset()
    assert grid.flags(1.2999e9) == {PatternFlag.OUT_OF_BAND}
    assert grid.flags(2.4e9) == {PatternFlag.OUT_OF_BAND}


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-04")
def test_frequency_tag_must_lie_in_its_band() -> None:
    with pytest.raises(PatternError, match="outside its declared band"):
        PatternInfo("p", GainQuantity.GAIN, Provenance.DATASHEET, 2.0e9, Band(1.3e9, 1.4e9))
    with pytest.raises(PatternError, match="go together"):
        PatternInfo("p", GainQuantity.GAIN, Provenance.DATASHEET, 2.0e9, None)
    with pytest.raises(PatternError, match="low <= high"):
        Band(1.4e9, 1.3e9)


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-01")
def test_grid_validation_errors() -> None:
    theta, phi = axes(10.0)
    good = np.zeros((theta.size, phi.size))
    with pytest.raises(PatternError, match="finite"):
        bad = good.copy()
        bad[4, 4] = np.inf
        PatternGrid(INFO, theta, phi, bad)
    with pytest.raises(PatternError, match="finite"):
        bad = good.copy()
        bad[4, 4] = np.nan
        PatternGrid(INFO, theta, phi, bad)
    with pytest.raises(PatternError, match="shape"):
        PatternGrid(INFO, theta, phi, good[:, :-1])
    with pytest.raises(PatternError, match="regular"):
        uneven = theta.copy()
        uneven[3] += 0.01
        PatternGrid(INFO, uneven, phi, good)
    with pytest.raises(PatternError, match="regular"):
        PatternGrid(INFO, theta[:-1], phi, good[:-1])  # stops short of 180 deg
    with pytest.raises(PatternError, match="theta = 0 deg varies with phi"):
        bad = good.copy()
        bad[0, 3] = 0.02
        PatternGrid(INFO, theta, phi, bad)
    with pytest.raises(PatternError, match="theta = 180 deg"):
        bad = good.copy()
        bad[-1, 3] = -0.5
        PatternGrid(INFO, theta, phi, bad)
    # Within the pole tolerance (0.01 dB) is accepted.
    ok = good.copy()
    ok[0, 3] = 0.005
    PatternGrid(INFO, theta, phi, ok)


@pytest.mark.unit
def test_lookup_rejects_theta_outside_the_sphere_and_passes_nan() -> None:
    grid = plane_grid()
    with pytest.raises(PatternError, match="theta"):
        grid.gain_dbi(-0.1, 0.0)
    with pytest.raises(PatternError, match="theta"):
        grid.gain_dbi(math.pi + 0.1, 0.0)
    out = grid.gain_dbi(np.array([np.nan, 1.0]), np.array([0.0, np.nan]))
    assert np.all(np.isnan(out))
    # theta = pi exactly is the last row.
    assert grid.gain_dbi(math.pi, 2.0) == 1.0


@pytest.mark.unit
@pytest.mark.req("CONV-5.4-04")
def test_grid_reserves_a_slot_for_complex_patterns() -> None:
    # Design doc 5.4: full complex patterns are a later extension; the data
    # structure reserves space. In v1 the slot exists and must be empty.
    grid = plane_grid()
    assert grid.cross_polar is None
    assert "cross_polar" in PatternGrid.__dataclass_fields__


@pytest.mark.property
@settings(max_examples=200, deadline=None)
@given(
    theta=st.floats(0.0, math.pi),
    phi=st.floats(-10.0, 10.0),
)
def test_lookup_lies_within_the_surrounding_node_values(theta: float, phi: float) -> None:
    rng = np.random.default_rng(11)
    t, p = axes(15.0)
    g = rng.uniform(-20.0, 10.0, (t.size, p.size))
    g[0, :] = 3.0
    g[-1, :] = -7.0
    grid = PatternGrid(INFO, t, p, g)
    value = float(grid.gain_dbi(theta, phi))
    step = math.radians(15.0)
    i = min(int(theta // step), t.size - 2)
    j = int((phi % (2 * math.pi)) // step) % p.size
    corners = g[[i, i, i + 1, i + 1], [j, (j + 1) % p.size, j, (j + 1) % p.size]]
    assert corners.min() - 1e-9 <= value <= corners.max() + 1e-9


@pytest.mark.unit
def test_sample_to_grid_samples_a_pattern_at_the_grid_nodes() -> None:
    from link_lyrebird.antenna import Isotropic, sample_to_grid

    grid = sample_to_grid(Isotropic(), INFO, math.radians(15.0), math.radians(30.0))
    assert grid.theta_rad.size == 13 and grid.phi_rad.size == 12
    assert np.array_equal(grid.gain_dbi_grid, np.zeros((13, 12)))
    with pytest.raises(PatternError, match="divide"):
        sample_to_grid(Isotropic(), INFO, math.radians(7.0), math.radians(30.0))
