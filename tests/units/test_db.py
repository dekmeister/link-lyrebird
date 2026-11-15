"""Decibel helpers (Stage 1; design doc section 3.1, decision 0004).

Expected values are closed-form results computed here with :mod:`math`, not
with the NumPy code under test.
"""

import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from link_lyrebird.units import (
    db_to_ratio,
    dbm_to_dbw,
    dbm_to_w,
    dbw_to_dbm,
    ratio_to_db,
    sum_powers_dbm,
    w_to_dbm,
)

# 10 log10(2) dB: the closed-form increase when two equal powers are summed.
# PLAN.md quotes it rounded as 3.0103 dB; the 1e-9 dB tolerance applies to the
# exact value 3.010299956639812 dB.
TEN_LOG10_2 = 10.0 * math.log10(2.0)
SUM_TOL_DB = 1e-9  # PLAN.md, Stage 1 exit criterion


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-03")
@pytest.mark.parametrize("level_dbm", [-150.0, -90.0, 0.0, 30.0, 60.0])
def test_two_equal_powers_sum_to_plus_3_0103_db(level_dbm: float) -> None:
    total = sum_powers_dbm([level_dbm, level_dbm])
    assert isinstance(total, float)
    assert abs(total - (level_dbm + TEN_LOG10_2)) <= SUM_TOL_DB


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-03")
def test_sum_is_linear_not_arithmetic() -> None:
    # 0 dBm + 10 dBm = 1 mW + 10 mW = 11 mW = 10 log10(11) dBm = 10.41393 dBm.
    # Adding dB values would give 10 dB; averaging would give 5 dBm.
    expected = 10.0 * math.log10(11.0)
    assert abs(sum_powers_dbm([0.0, 10.0]) - expected) <= SUM_TOL_DB


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-03")
def test_sum_along_an_axis() -> None:
    levels = np.array([[0.0, 0.0, 0.0], [10.0, 10.0, 10.0]])
    total = sum_powers_dbm(levels, axis=1)
    # Three equal powers: +10 log10(3) dB.
    expected = np.array([0.0, 10.0]) + 10.0 * math.log10(3.0)
    assert isinstance(total, np.ndarray)
    np.testing.assert_allclose(total, expected, rtol=0, atol=SUM_TOL_DB)


@pytest.mark.unit
def test_zero_power_contributes_nothing() -> None:
    # 0 W is -inf dBm; adding it leaves the total unchanged.
    assert sum_powers_dbm([-math.inf, 7.0]) == pytest.approx(7.0, abs=SUM_TOL_DB)


@pytest.mark.unit
def test_missing_value_makes_the_sum_missing() -> None:
    assert math.isnan(sum_powers_dbm([0.0, math.nan]))
    total = sum_powers_dbm(np.array([[0.0, math.nan], [0.0, 0.0]]), axis=1)
    assert isinstance(total, np.ndarray)
    assert math.isnan(total[0])
    assert total[1] == pytest.approx(TEN_LOG10_2, abs=SUM_TOL_DB)


@pytest.mark.unit
def test_empty_sum_is_an_error() -> None:
    with pytest.raises(ValueError, match="empty"):
        sum_powers_dbm([])
    with pytest.raises(ValueError, match="empty"):
        sum_powers_dbm(np.zeros((2, 0)), axis=1)


@pytest.mark.unit
@pytest.mark.req("CONV-3-02")
def test_reference_levels() -> None:
    # 1 W = 1000 mW = 10 log10(1000) dBm = 30 dBm; 1 mW = 0 dBm; 0 dBW = 30 dBm.
    assert w_to_dbm(1.0) == pytest.approx(30.0, abs=1e-12)
    assert w_to_dbm(1e-3) == pytest.approx(0.0, abs=1e-12)
    assert dbm_to_w(30.0) == pytest.approx(1.0, rel=1e-15)
    assert dbw_to_dbm(0.0) == 30.0
    assert dbm_to_dbw(30.0) == 0.0
    assert db_to_ratio(10.0) == pytest.approx(10.0, rel=1e-15)
    assert ratio_to_db(100.0) == pytest.approx(20.0, abs=1e-12)


@pytest.mark.unit
def test_zero_and_negative_linear_values() -> None:
    assert w_to_dbm(0.0) == -math.inf
    assert ratio_to_db(0.0) == -math.inf
    with pytest.raises(ValueError, match="must not be negative"):
        w_to_dbm(-1e-3)
    with pytest.raises(ValueError, match="must not be negative"):
        ratio_to_db(np.array([1.0, -2.0]))
    # Missing values pass through as missing.
    assert math.isnan(w_to_dbm(math.nan))


@pytest.mark.unit
def test_arrays_keep_their_shape() -> None:
    levels = np.array([[0.0, 10.0], [20.0, 30.0]])
    for result in (dbm_to_w(levels), db_to_ratio(levels), dbw_to_dbm(levels), dbm_to_dbw(levels)):
        assert isinstance(result, np.ndarray)
        assert result.shape == (2, 2)
    assert w_to_dbm(dbm_to_w(levels)).shape == (2, 2)
    assert ratio_to_db(db_to_ratio(levels)).shape == (2, 2)


# Round-trip tolerance. 10^(x/10) and 10 log10(r) each carry a few units in the
# last place of relative error, which becomes an absolute error of about
# 4.3 x (a few) x 2.2e-16 dB, roughly 1e-15 dB, whatever the size of x. For
# |x| >= 1 dB that is far inside 1e-12 relative (PLAN.md, Stage 1). For
# |x| < 1 dB a relative bound is not meaningful (at x = 0 any error is
# infinitely large relative to x), so the bound is 1e-12 dB absolute there.
def _db_close(result: float, original: float) -> bool:
    return abs(result - original) <= 1e-12 * max(abs(original), 1.0)


@pytest.mark.property
@given(st.floats(min_value=-300.0, max_value=300.0, allow_nan=False))
def test_db_to_linear_to_db_round_trip(value_db: float) -> None:
    assert _db_close(ratio_to_db(db_to_ratio(value_db)), value_db)
    assert _db_close(w_to_dbm(dbm_to_w(value_db)), value_db)


@pytest.mark.property
@given(st.floats(min_value=1e-30, max_value=1e30, allow_nan=False))
def test_linear_to_db_to_linear_round_trip(value: float) -> None:
    assert math.isclose(db_to_ratio(ratio_to_db(value)), value, rel_tol=1e-12)
    assert math.isclose(dbm_to_w(w_to_dbm(value)), value, rel_tol=1e-12)


@pytest.mark.property
@given(st.lists(st.floats(min_value=-200.0, max_value=60.0), min_size=1, max_size=20))
def test_sum_matches_closed_form(levels_dbm: list[float]) -> None:
    # Closed form with math, summing in watts: 10 log10(sum 10^(P_i/10)) dBm.
    expected = 10.0 * math.log10(math.fsum(10.0 ** (p / 10.0) for p in levels_dbm))
    assert abs(sum_powers_dbm(levels_dbm) - expected) <= SUM_TOL_DB
    # The sum is never below the largest term and never more than
    # 10 log10(n) dB above it.
    total = sum_powers_dbm(levels_dbm)
    assert total >= max(levels_dbm) - SUM_TOL_DB
    assert total <= max(levels_dbm) + 10.0 * math.log10(len(levels_dbm)) + SUM_TOL_DB
