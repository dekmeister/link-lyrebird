"""Free-space loss, noise and link budget assembly (Stage 6; design doc section 6).

Expected values: PLAN.md Stage 6 for free-space loss and kTB; the three
budgets in hand_budgets.md beside this file (formulas and inputs there).
Tolerance 0.01 dB, as PLAN.md states; the hand values are given to 1e-4 dB.
"""

import math

import numpy as np
import pytest

from link_lyrebird.linkbudget import (
    NoiseModel,
    Radios,
    margin_db,
    noise_power_dbm,
    received_power_dbm,
    snr_db,
)
from link_lyrebird.propagation import free_space_loss_db

TOL_DB = 0.01


@pytest.mark.unit
@pytest.mark.req("CONV-6.1-01")
def test_free_space_loss_at_1000_mhz_and_100_km() -> None:
    # PLAN.md Stage 6: 132.45 dB (0.01 dB).
    assert float(free_space_loss_db(100e3, 1000e6)) == pytest.approx(132.45, abs=TOL_DB)
    # 6.02 dB per doubling of distance and of frequency (20 log10 2), exactly.
    a = float(free_space_loss_db(1e3, 1e9))
    assert float(free_space_loss_db(2e3, 1e9)) - a == pytest.approx(20 * math.log10(2), abs=1e-12)
    assert float(free_space_loss_db(1e3, 2e9)) - a == pytest.approx(20 * math.log10(2), abs=1e-12)


@pytest.mark.unit
def test_free_space_loss_is_undefined_at_zero_distance() -> None:
    out = free_space_loss_db(np.array([0.0, -1.0, np.nan, 1.0]), 1e9)
    assert np.isnan(out[:3]).all() and np.isfinite(out[3])
    with pytest.raises(ValueError, match="frequency"):
        free_space_loss_db(1.0, 0.0)


@pytest.mark.unit
@pytest.mark.req("CONV-6.2-01")
def test_thermal_noise_290_k_1_mhz() -> None:
    # PLAN.md Stage 6: k T B = 1.380649e-23 x 290 x 1e6 = 4.0039e-15 W;
    # 10 log10(4.0039e-15 / 1e-3) = -113.975 dBm.
    assert noise_power_dbm(290.0, 1e6) == pytest.approx(-113.98, abs=TOL_DB)
    with pytest.raises(ValueError):
        noise_power_dbm(0.0, 1e6)


def budget(
    pt_dbm: float,
    l_tx: float,
    g_t: float,
    f_hz: float,
    d_m: float,
    l_pol: float,
    g_r: float,
    l_rx: float,
    *,
    nf: float | None = None,
    b_hz: float | None = None,
    t_a: float | None = None,
    t_phys: float | None = None,
    snr_req: float | None = None,
    sensitivity: float | None = None,
) -> dict[str, float | None]:
    noise = None
    if sensitivity is None:
        assert nf is not None and b_hz is not None and t_a is not None
        noise = NoiseModel.build(t_a, t_phys, l_rx, nf, b_hz)
    radios = Radios(pt_dbm, l_tx, l_rx, noise, snr_req, sensitivity)
    fsl = float(free_space_loss_db(d_m, f_hz))
    pr = float(received_power_dbm(radios, g_t, fsl, l_pol, g_r))
    snr = snr_db(radios, pr)
    return {
        "fsl": fsl,
        "pr": pr,
        "tsys": None if noise is None else noise.system_temperature_k,
        "n": None if noise is None else noise.noise_power_dbm,
        "snr": None if snr is None else float(snr),
        "margin": float(margin_db(radios, pr)),
    }


@pytest.mark.unit
@pytest.mark.req("CONV-6.1-01")
@pytest.mark.req("CONV-6.2-01")
@pytest.mark.req("CONV-6.2-02")
def test_hand_worked_budget_a() -> None:
    got = budget(
        40.0,
        2.0,
        6.0,
        1.35e9,
        25e3,
        0.0,
        2.15,
        1.5,
        nf=4.0,
        b_hz=500e3,
        t_a=290.0,
        t_phys=290.0,
        snr_req=9.0,
    )
    assert got["fsl"] == pytest.approx(123.0133, abs=TOL_DB)
    assert got["pr"] == pytest.approx(-78.3633, abs=TOL_DB)
    assert got["tsys"] == pytest.approx(1028.959, abs=0.01)  # kelvin, 0.01 K
    assert got["n"] == pytest.approx(-111.4855, abs=TOL_DB)
    assert got["snr"] == pytest.approx(34.6222, abs=TOL_DB)
    assert got["margin"] == pytest.approx(25.6222, abs=TOL_DB)


@pytest.mark.unit
@pytest.mark.req("CONV-6.1-01")
@pytest.mark.req("CONV-6.2-04")
def test_hand_worked_budget_b_sensitivity_mode() -> None:
    got = budget(30.0, 0.5, -3.0, 433e6, 3.7e3, 10 * math.log10(2), 0.0, 0.0, sensitivity=-110.0)
    assert got["fsl"] == pytest.approx(96.5416, abs=TOL_DB)
    assert got["pr"] == pytest.approx(-73.0519, abs=TOL_DB)
    assert got["snr"] is None and got["n"] is None
    assert got["margin"] == pytest.approx(36.9481, abs=TOL_DB)


@pytest.mark.unit
@pytest.mark.req("CONV-6.1-01")
@pytest.mark.req("CONV-6.2-01")
def test_hand_worked_budget_c_no_feeder() -> None:
    got = budget(
        10 * math.log10(2 / 1e-3),
        1.0,
        10.0,
        2.4e9,
        120e3,
        10 * math.log10(4),
        5.0,
        0.0,
        nf=2.0,
        b_hz=10e6,
        t_a=150.0,
        snr_req=3.0,
    )
    assert got["fsl"] == pytest.approx(141.6356, abs=TOL_DB)
    assert got["pr"] == pytest.approx(-100.6459, abs=TOL_DB)
    assert got["tsys"] == pytest.approx(319.619, abs=0.01)
    assert got["n"] == pytest.approx(-103.5528, abs=TOL_DB)
    assert got["snr"] == pytest.approx(2.9069, abs=TOL_DB)
    assert got["margin"] == pytest.approx(-0.0931, abs=TOL_DB)


@pytest.mark.unit
def test_radios_need_exactly_one_margin_mode() -> None:
    noise = NoiseModel.build(290.0, None, 0.0, 3.0, 1e6)
    with pytest.raises(ValueError, match="exactly one margin mode"):
        Radios(30.0, 0.0, 0.0, noise, 3.0, -100.0)
    with pytest.raises(ValueError, match="exactly one margin mode"):
        Radios(30.0, 0.0, 0.0, None, None, None)
    with pytest.raises(ValueError, match="physical temperature"):
        NoiseModel.build(290.0, None, 1.0, 3.0, 1e6)
