"""ITU-R P.526-16 diffraction functions (decision 0017; PLAN.md Stage 8).

Oracles:

- Fresnel integrals: numerical integration (SciPy quad) of the definitions,
  P.526-16 eqs 7a and 7b, independent of the Boersma series of eq. 8.
- J(nu): eq. 30 at nu = 0 in closed form (C = S = 0, J = 20 log10 2 =
  6.0206 dB); eq. 31 evaluated by hand.
- Sections 3.1.1, 3.2 and 4.5.1: hand calculations from the printed
  equations, with each step shown. They were worked with a calculator script
  that does not import link_lyrebird.

Constants used by hand: c = 299 792 458 m/s; a_e = 4/3 R1 = 8 494 678.36 m
(R1 = 6 371 008.771 m, WGS 84 mean radius, decision 0019).
"""

import math

import numpy as np
import pytest
from scipy.integrate import quad

from link_lyrebird.propagation.p526 import (
    K_NU_DB,
    Ground,
    bullington,
    bullington_j_db,
    fresnel_cs,
    general_path_loss,
    knife_edge_loss_approx_db,
    knife_edge_loss_db,
    spherical_earth_loss_db,
)

A_E_M = 4.0 / 3.0 * 6_371_008.771415
LAND_H = Ground(permittivity=15.0, conductivity_s_per_m=0.005, polarisation="horizontal")


def _quad_cs(nu: float) -> tuple[float, float]:
    c = quad(lambda s: math.cos(math.pi * s * s / 2.0), 0.0, nu, limit=400)[0]
    s = quad(lambda s: math.sin(math.pi * s * s / 2.0), 0.0, nu, limit=400)[0]
    return c, s


@pytest.mark.unit
@pytest.mark.parametrize(
    "nu", [-3.0, -1.2, -0.3, 0.0, 0.3, 1.0, 1.5, math.sqrt(8.0 / math.pi), 1.6, 2.0, 3.0, 5.0]
)
def test_fresnel_integrals_match_numerical_integration(nu: float) -> None:
    # sqrt(8/pi) = 1.5958 is where x = 0.5 pi nu^2 = 4 switches eq. 8a to eq. 8b.
    # Tolerance 1e-8: the Boersma coefficients are printed to 9 decimal places, and twelve
    # terms of rounding at 5e-10 each stay below that; quad's own error is ~1e-12.
    c, s = fresnel_cs(nu)
    c_ref, s_ref = _quad_cs(nu)
    assert c == pytest.approx(c_ref, abs=1e-8)
    assert s == pytest.approx(s_ref, abs=1e-8)


@pytest.mark.unit
def test_knife_edge_loss_at_grazing_is_6_02_db() -> None:
    # PLAN.md Stage 8: J(0) = 6.02 dB (0.05 dB). Eq. 30 at nu = 0: C = S = 0, so
    # J = -20 log10(sqrt(1 + 0) / 2) = 20 log10 2 = 6.020600 dB.
    assert knife_edge_loss_db(0.0) == pytest.approx(6.02, abs=0.05)
    assert knife_edge_loss_db(0.0) == pytest.approx(20.0 * math.log10(2.0), abs=1e-9)
    # Eq. 31: 6.9 + 20 log10(sqrt(0.01 + 1) - 0.1) = 6.9 + 20 log10(0.904988) = 6.032852 dB.
    assert knife_edge_loss_approx_db(0.0) == pytest.approx(6.02, abs=0.05)
    assert knife_edge_loss_approx_db(0.0) == pytest.approx(6.032852, abs=1e-6)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("nu", "expected_db"),
    [
        # Eq. 31 by hand, 6.9 + 20 log10(sqrt((nu - 0.1)^2 + 1) + nu - 0.1):
        (-0.5, 1.959250),  # sqrt(1.36) - 0.6 = 0.566190; 20 log10 = -4.940750
        (1.0, 13.925729),  # sqrt(1.81) + 0.9 = 2.245362; 20 log10 = 7.025729
        (2.4, 20.539266),  # sqrt(6.29) + 2.3 = 4.807992; 20 log10 = 13.639266
    ],
)
def test_knife_edge_approximation_hand_values(nu: float, expected_db: float) -> None:
    assert knife_edge_loss_approx_db(nu) == pytest.approx(expected_db, abs=1e-6)


@pytest.mark.unit
@pytest.mark.parametrize("nu", [-0.7, -0.3, 0.0, 0.5, 1.0, 2.0, 3.0])
def test_eq30_matches_the_fresnel_integrals_by_quadrature(nu: float) -> None:
    # Eq. 30 with C and S from quad (eqs 7a, 7b). 1e-6 dB: a 1e-8 error in C or S moves
    # |.| by at most ~2e-8 relative, i.e. ~2e-7 dB.
    c, s = _quad_cs(nu)
    expected = -20.0 * math.log10(math.sqrt((1 - c - s) ** 2 + (c - s) ** 2) / 2.0)
    assert knife_edge_loss_db(nu) == pytest.approx(expected, abs=1e-6)


@pytest.mark.unit
def test_bullington_j_is_zero_at_and_below_minus_0_78() -> None:
    # Eq. 52: "J is given by equation (31) for nu greater than -0.78, and is zero otherwise".
    assert bullington_j_db(-0.78) == 0.0
    assert bullington_j_db(-2.0) == 0.0
    assert bullington_j_db(-0.77) == pytest.approx(knife_edge_loss_approx_db(-0.77))
    assert math.isnan(knife_edge_loss_approx_db(-0.78))


@pytest.mark.unit
def test_k_nu_is_the_slope_of_eq30_at_grazing() -> None:
    # Decision 0017: 20 / ln 10 = 8.68589 dB per unit nu. Central difference of eq. 30 at 0
    # with h = 1e-5 has truncation error ~h^2 J''' / 6, far below 1e-4.
    h = 1e-5
    slope = (knife_edge_loss_db(h) - knife_edge_loss_db(-h)) / (2 * h)
    k_nu = K_NU_DB
    assert k_nu == pytest.approx(8.68589, abs=1e-5)
    assert slope == pytest.approx(K_NU_DB, abs=1e-4)


# --------------------------------------------------------------------------
# Section 3.1.1 and 3.2
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_smooth_earth_beyond_the_horizon_hand_case() -> None:
    # f = 1 GHz, h1 = h2 = 10 m, d = 50 km, horizontal, eps = 15, sigma = 0.005 S/m.
    # Eq. 21: d_los = sqrt(2 a_e) (sqrt 10 + sqrt 10) = 4 121.81 x 6.32456 = 26 068.6 m < d,
    # so section 3.1.1 applies directly.
    # Eq. 11a: K_H = 0.36 (8 494.678 x 1 000)^(-1/3) [(14)^2 + (0.09)^2]^(-1/4) = 4.71540e-4;
    # eq. 16: beta = 0.99999936. Eq. 14a: X = 2.188 beta 1000^(1/3) 8 494.678^(-2/3) 50
    # = 2.627760; eq. 17a: F = 11 + 10 log10 X - 17.6 X = -31.052724 dB.
    # Eq. 15a: Y = 9.575e-3 beta 1000^(2/3) 8 494.678^(-1/3) 10 = 0.469270 = B (< 2);
    # eq. 18a: G = 20 log10(B + 0.1 B^3) = -6.382349 dB (floor 2 + 20 log10 K = -64.5 dB).
    # Loss = -(F + 2 G) = 43.817421 dB.
    loss = spherical_earth_loss_db(50_000.0, 10.0, 10.0, A_E_M, 1e9, LAND_H)
    assert loss == pytest.approx(43.817421, abs=1e-5)  # hand value rounded to 1e-6


@pytest.mark.unit
def test_smooth_earth_interpolated_region_hand_case() -> None:
    # As above but d = 20 km < d_los = 26 068.6 m. Eq. 22d: c = 0; eq. 22e:
    # m = 20 000^2 / (4 a_e x 20) = 0.588604; eq. 22c with c = 0: b = 2 sqrt((m + 1)/(3m))
    # cos(pi/3 + pi/6) = 0, so d1 = d2 = 10 km (eqs 22a, 22b).
    # Eq. 22: h = 10 - 10 000^2 / (2 a_e) = 4.113962 m. Eq. 23: h_req = 0.552 sqrt(10 000 x
    # 10 000 x 0.299792458 / 20 000) = 21.371472 m; h < h_req.
    # Eq. 24: a_em = 0.5 (20 000 / (2 sqrt 10))^2 = 5 000 000 m. Section 3.1.1 with a_em:
    # X = 1.496570 (< 1.6, eq. 17b): F = -20 log10 X - 5.6488 X^1.425 = -13.535827 dB;
    # Y = B = 0.559949, G = -4.768883 dB; A_h = 13.535827 + 2 x 4.768883 = 23.073594 dB.
    # Eq. 25: A = (1 - 4.113962 / 21.371472) x 23.073594 = 18.631977 dB.
    loss = spherical_earth_loss_db(20_000.0, 10.0, 10.0, A_E_M, 1e9, LAND_H)
    assert loss == pytest.approx(18.631977, abs=1e-5)


@pytest.mark.unit
def test_smooth_earth_unequal_heights_order_matters_in_eq22() -> None:
    # h1 = 10 m, h2 = 30 m, d = 20 km: c = -0.5, m = 0.294302, b = -0.400967,
    # d1 = 5 990.331 m (nearer the lower antenna), h = 11.050617 m, h_req = 19.578246 m,
    # a_em = 2 679 491.92 m, A_h = 18.805877 dB, A = (1 - h/h_req) A_h = 8.191210 dB.
    loss = spherical_earth_loss_db(20_000.0, 10.0, 30.0, A_E_M, 1e9, LAND_H)
    assert loss == pytest.approx(8.191210, abs=1e-5)
    # Swapping the antennas gives the same loss (the geometry is mirrored).
    assert spherical_earth_loss_db(20_000.0, 30.0, 10.0, A_E_M, 1e9, LAND_H) == pytest.approx(
        loss, abs=1e-9
    )


@pytest.mark.unit
def test_smooth_earth_clear_path_is_zero() -> None:
    # h1 = h2 = 100 m, d = 10 km: h = 100 - 5 000^2 / (2 a_e) = 98.528 m > h_req = 15.112 m
    # (eq. 23), so the loss is zero.
    assert spherical_earth_loss_db(10_000.0, 100.0, 100.0, A_E_M, 1e9, LAND_H) == 0.0


@pytest.mark.unit
def test_vertical_polarisation_uses_k_v() -> None:
    # Same as the 50 km case, vertical: eq. 12a K_V = K_H sqrt(15^2 + 0.09^2) = 7.07322e-3,
    # beta = 0.99985494 (eq. 16); X = 2.627381, F = -31.046672, Y = 0.469202,
    # B = 0.469134, G = -6.384966; loss = 43.816603 dB (horizontal: 43.817421 dB).
    vertical = Ground(15.0, 0.005, "vertical")
    loss = spherical_earth_loss_db(50_000.0, 10.0, 10.0, A_E_M, 1e9, vertical)
    assert loss == pytest.approx(43.816603, abs=1e-5)


# --------------------------------------------------------------------------
# Section 4.5
# --------------------------------------------------------------------------


def _ridge_profile(n: int = 1001) -> tuple[np.ndarray, np.ndarray]:
    """10 km path, zero height except a 60 m triangular ridge (half width 500 m) at 5 km."""
    d = np.linspace(0.0, 10_000.0, n)
    h = np.clip(60.0 * (1.0 - np.abs(d - 5_000.0) / 500.0), 0.0, None)
    return d, h


@pytest.mark.unit
def test_bullington_single_ridge_hand_case() -> None:
    # Eqs 49 to 57, f = 1 GHz, h_ts = h_rs = 20 m, ridge peak 60 m at 5 km of d = 10 km.
    # C_e = 1 / 8 494.678 km = 1.177208e-4 km^-1. At the crest 500 C_e 5 x 5 = 1.471510 m.
    # Eq. 49: S_tim = (60 + 1.471510 - 20) / 5 = 8.294302 m/km (the crest: a flank point x km
    # nearer the transmitter loses 60 x / 0.5 in height but only x in distance, and
    # 5 / 0.5 > 1). Eq. 50: S_tr = 0, so case 2 (trans-horizon).
    # Eq. 53: S_rim = 8.294302 (symmetric). Eq. 54: d_b = (0 + 8.294302 x 10) / 16.588604 = 5 km.
    # Eq. 55: nu_b = [20 + 8.294302 x 5 - (20 x 5 + 20 x 5) / 10] sqrt(0.002 x 10 /
    # (0.299792458 x 5 x 5)) = 41.471510 x 0.0516576 = 2.142321.
    # Eq. 56 (J by eq. 31): L_uc = 19.602273 dB. Eq. 57: L_b = 19.602273 + [1 - exp(-19.602273
    # / 6)] (10 + 0.2) = 29.413461 dB. Not J(nu): eq. 57 adds 9.81 dB (decision 0017).
    d, h = _ridge_profile()
    result = bullington(d, h, 20.0, 20.0, A_E_M, 1e9)
    assert result.trans_horizon
    assert result.distance_m == pytest.approx(5_000.0, abs=1e-6)
    assert result.nu == pytest.approx(2.142321, abs=1e-6)
    assert result.knife_edge_db == pytest.approx(19.602273, abs=1e-5)
    assert result.loss_db == pytest.approx(29.413461, abs=1e-5)


@pytest.mark.unit
def test_bullington_clear_path_adds_nothing() -> None:
    # Antennas at 200 m over the same ridge: nu_max (eq. 51) at the crest is
    # (61.47 - 200) x 0.05166 = -7.16 < -0.78, so L_uc = 0 (eq. 52) and L_b = 0 (eq. 57).
    d, h = _ridge_profile()
    result = bullington(d, h, 200.0, 200.0, A_E_M, 1e9)
    assert not result.trans_horizon
    assert result.knife_edge_db == 0.0 and result.loss_db == 0.0


@pytest.mark.unit
def test_general_path_over_a_smooth_zero_profile_is_the_larger_of_its_parts() -> None:
    # A zero profile gives h_st = h_sr = 0 (eqs 58 to 63: v1 = v2 = 0), so h_ts' = h_ts and
    # the smooth-path Bullington equals the actual one: L = max(L_ba, L_sph) by eq. 66.
    d = np.linspace(0.0, 50_000.0, 501)
    result = general_path_loss(d, np.zeros_like(d), 10.0, 10.0, A_E_M, 1e9, LAND_H)
    assert result.hts_eff_m == 10.0 and result.hrs_eff_m == 10.0
    assert result.smooth.loss_db == pytest.approx(result.actual.loss_db, abs=1e-12)
    # L_sph is the section 3.2 value worked by hand above (43.817421 dB).
    assert result.spherical_db == pytest.approx(43.817421, abs=1e-5)
    assert result.loss_db == pytest.approx(max(result.actual.loss_db, 43.817421), abs=1e-5)
