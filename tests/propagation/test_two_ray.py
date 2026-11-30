"""Two-ray ground reflection (PLAN.md Stage 9; decision 0021).

Oracles:

- The complex Fresnel reflection coefficients of a plane boundary, written
  out here from first principles, for the real-arithmetic form of ITU-R
  P.528-5 Annex 2 section 9 (eqs 67 to 77). With the time convention
  exp(j w t) the ground's relative permittivity is eta = eps_r - j X, where
  X = sigma / (w eps_0); P.528-5 eq. (67) writes X = 18 000 sigma / f(MHz),
  rounding 1 / (2 pi eps_0 1e6) = 17 975.1 to 18 000, and the comparison uses
  the same X so that only the algebra is tested. With s = sin(psi),
  c = cos(psi):
      Gamma_h = (s - sqrt(eta - c^2)) / (s + sqrt(eta - c^2))
      Gamma_v = (eta s - sqrt(eta - c^2)) / (eta s + sqrt(eta - c^2))
  P.528-5 gives R_g = |Gamma| and phi_g = -arg(Gamma) (the conjugate, the
  convention its eq. (62) adds the path phase to).
- The image method for a perfect reflector (Gamma = -1): the field at the
  receiver is exp(-j k r_0) / r_0 - exp(-j k r_12) / r_12, computed here from
  the terminals' coordinates.
- The plane-Earth (fourth-power) law, the far limit of the image method.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from link_lyrebird.propagation.two_ray import (
    SPEED_OF_LIGHT_M_PER_S,
    combine_db,
    curvature_phase_error_rad,
    flat_geometry,
    reflection_coefficient,
    two_ray_loss_db,
)

C = SPEED_OF_LIGHT_M_PER_S


def _fresnel(psi: np.ndarray, f_hz: float, eps: float, sigma: float, pol: str) -> np.ndarray:
    eta = eps - 1j * 18_000.0 * sigma / (f_hz / 1e6)
    root = np.sqrt(eta - np.cos(psi) ** 2)
    s = np.sin(psi)
    if pol == "horizontal":
        out: np.ndarray = (s - root) / (s + root)
    else:
        out = (eta * s - root) / (eta * s + root)
    return out


GROUNDS = [(15.0, 0.005), (80.0, 5.0), (4.0, 0.001), (30.0, 0.0)]


@pytest.mark.unit
@pytest.mark.parametrize("pol", ["horizontal", "vertical"])
@pytest.mark.parametrize("f_hz", [30e6, 1.35e9, 18e9])
@pytest.mark.parametrize(("eps", "sigma"), GROUNDS)
def test_reflection_coefficient_is_the_fresnel_coefficient(
    pol: str, f_hz: float, eps: float, sigma: float
) -> None:
    # 1e-12: both sides are the same quantity computed two ways in float64; the
    # magnitudes are at most 1 and the round-off of the square roots is ~1e-15.
    psi = np.linspace(1e-4, math.pi / 2 - 1e-4, 41)
    r_g, phi_g = reflection_coefficient(psi, f_hz, eps, sigma, pol)  # type: ignore[arg-type]
    gamma = _fresnel(psi, f_hz, eps, sigma, pol)
    assert np.allclose(r_g, np.abs(gamma), rtol=0.0, atol=1e-12)
    assert np.allclose(np.exp(1j * phi_g), np.exp(-1j * np.angle(gamma)), rtol=0.0, atol=1e-12)


@pytest.mark.unit
def test_printed_vertical_phase_would_fail_this_check() -> None:
    # Decision 0021: P.528-5 eq. (75), vertical, prints arctan2(eps s - Q, eps s - P). That
    # phase is not the Fresnel phase; the check above must be able to fail on it.
    psi = np.linspace(0.01, 1.5, 15)
    f_hz, eps, sigma = 1.35e9, 15.0, 0.005
    s, c = np.sin(psi), np.cos(psi)
    x = 18_000.0 * sigma / (f_hz / 1e6)
    y = eps - c**2
    p = np.sqrt(0.5 * (np.sqrt(y**2 + x**2) + y))
    q = x / (2.0 * p)
    printed = np.arctan2(eps * s - q, eps * s - p) - np.arctan2(x * s + q, eps * s + p)
    gamma = _fresnel(psi, f_hz, eps, sigma, "vertical")
    assert np.max(np.abs(np.exp(1j * printed) - np.exp(-1j * np.angle(gamma)))) > 0.1


@pytest.mark.unit
def test_limits_of_the_reflection_coefficient() -> None:
    # At grazing incidence both polarisations reflect with Gamma = -1 (|Gamma| = 1, phase
    # pi). A lossless dielectric reflects vertical polarisation not at all at the Brewster
    # angle, tan(psi_B) = 1 / sqrt(eps_r); horizontal polarisation has no such angle.
    for pol in ("horizontal", "vertical"):
        r_g, phi_g = reflection_coefficient(np.array([1e-9]), 1e9, 15.0, 0.005, pol)  # type: ignore[arg-type]
        assert r_g[0] == pytest.approx(1.0, abs=1e-6)
        assert abs(np.exp(1j * phi_g[0]) - (-1.0)) < 1e-6
    psi_b = math.atan(1.0 / math.sqrt(9.0))
    r_v, _ = reflection_coefficient(np.array([psi_b]), 1e9, 9.0, 0.0, "vertical")
    r_h, _ = reflection_coefficient(np.array([psi_b]), 1e9, 9.0, 0.0, "horizontal")
    assert r_v[0] < 1e-12
    assert r_h[0] > 0.5
    # Swapping the polarisation changes the coefficient away from grazing.
    assert abs(r_v[0] - r_h[0]) > 0.5


def _image_loss_db(d: float, h1: float, h2: float, f_hz: float) -> float:
    """-20 log10(|E| r_0) for a perfect reflector, by the image method from coordinates."""
    k = 2.0 * math.pi * f_hz / C
    tx = np.array([0.0, h1])
    rx = np.array([d, h2])
    image = np.array([0.0, -h1])  # the transmitter mirrored in the surface z = 0
    r0 = float(np.linalg.norm(rx - tx))
    r12 = float(np.linalg.norm(rx - image))
    e = np.exp(-1j * k * r0) / r0 - np.exp(-1j * k * r12) / r12
    return -20.0 * math.log10(abs(e) * r0)


# Three geometries: ground station to low aircraft at L band; ship to ship at UHF over
# sea; a mast to a vehicle at VHF.
GEOMETRIES = [
    (5_000.0, 30.0, 300.0, 1.35e9),
    (12_000.0, 20.0, 15.0, 400e6),
    (800.0, 10.0, 2.0, 150e6),
]


@pytest.mark.construct
@pytest.mark.req("CONV-10.4-05")
@pytest.mark.parametrize(("d", "h1", "h2", "f_hz"), GEOMETRIES)
def test_perfect_reflector_matches_the_image_method(
    d: float, h1: float, h2: float, f_hz: float
) -> None:
    # R_g = 1, phi_g = pi is Gamma = -1 in P.528-5's convention. 1e-9 dB: two float64
    # evaluations of the same closed form; the path difference is computed without
    # cancellation in the code and by subtraction here (r ~ 1e4 m, so ~1e-12 m error).
    geometry = flat_geometry(d, h1, h2)
    ours = combine_db(geometry, f_hz, np.array(1.0), np.array(math.pi), 1.0)
    assert float(ours) == pytest.approx(_image_loss_db(d, h1, h2, f_hz), abs=1e-9)


def _null_distance(dr: float, h1: float, h2: float) -> float:
    # r_12 - r_0 = D with r_12 = sqrt(d^2 + a^2), r_0 = sqrt(d^2 + b^2), a = h1 + h2,
    # b = h2 - h1: squaring sqrt(d^2 + a^2) = r_0 + D gives a^2 - b^2 - D^2 = 2 D r_0, so
    # r_0 = (a^2 - b^2 - D^2) / (2 D) and d = sqrt(r_0^2 - b^2).
    a, b = h1 + h2, h2 - h1
    r0 = (a * a - b * b - dr * dr) / (2.0 * dr)
    return math.sqrt(r0 * r0 - b * b)


@pytest.mark.construct
@pytest.mark.req("CONV-10.4-05")
@pytest.mark.parametrize(("d", "h1", "h2", "f_hz"), GEOMETRIES)
def test_perfect_reflector_nulls_fall_where_the_path_difference_is_whole_wavelengths(
    d: float, h1: float, h2: float, f_hz: float
) -> None:
    # Gamma = -1: the rays cancel most where k dr = 2 pi n, giving -20 log10(1 - r_0/r_12)
    # there (not infinite, since r_12 > r_0), and add most at k dr = (2n + 1) pi, giving
    # -20 log10(1 + r_0/r_12). Take the n nearest to the geometry's own path difference.
    # (The loss's exact extremes sit slightly off these points, because r_0/r_12 also varies
    # with distance; the closed-form values at the points are the oracle.)
    lam = C / f_hz
    n = max(1, round(flat_geometry(d, h1, h2).path_difference_m[()] / lam))
    for dr, sign in ((n * lam, -1.0), ((n + 0.5) * lam, 1.0)):
        dn = _null_distance(dr, h1, h2)
        g = flat_geometry(dn, h1, h2)
        assert float(g.path_difference_m) == pytest.approx(dr, rel=1e-12)
        expected = -20.0 * math.log10(1.0 + sign * float(g.direct_m / g.reflected_m))
        here = float(combine_db(g, f_hz, np.array(1.0), np.array(math.pi), 1.0))
        assert here == pytest.approx(expected, abs=1e-9)


@pytest.mark.construct
@pytest.mark.req("CONV-10.4-05")
def test_far_from_the_source_the_loss_follows_the_fourth_power_law() -> None:
    # Plane-Earth law: with Gamma = -1, |1 - rho e^{j x}| -> x = k dr ~ 4 pi h1 h2 / (lambda d)
    # for d >> h, so free-space loss plus the two-ray term tends to 20 log10(d^2 / (h1 h2)).
    # Bound: |1 - e^{jx}| = 2 sin(x/2) = x (1 - x^2/24 + ...), an error of 8.686 x^2/24 dB;
    # 1 - rho ~ 2 h1 h2 / d^2 adds (1 - rho)/x relative, and dr = 2 h1 h2 / d (1 + O(h^2/d^2)).
    # Here (h1 10 m, h2 2 m, 100 MHz, d >= 20 km) x <= 4.2e-3: about 6e-6 dB, 4.8e-4
    # relative and 1e-6 relative; 1e-3 dB covers all three.
    f_hz, h1, h2 = 100e6, 10.0, 2.0
    lam = C / f_hz
    for d in (20e3, 50e3, 200e3):
        g = flat_geometry(d, h1, h2)
        fsl = 20.0 * math.log10(4.0 * math.pi * float(g.direct_m) / lam)
        total = fsl + float(combine_db(g, f_hz, np.array(1.0), np.array(math.pi), 1.0))
        assert total == pytest.approx(20.0 * math.log10(d * d / (h1 * h2)), abs=1e-3)
    # 40 dB per decade.
    a = [
        20.0 * math.log10(4.0 * math.pi * float(flat_geometry(d, h1, h2).direct_m) / lam)
        + float(combine_db(flat_geometry(d, h1, h2), f_hz, np.array(1.0), np.array(math.pi), 1.0))
        for d in (20e3, 200e3)
    ]
    assert a[1] - a[0] == pytest.approx(40.0, abs=2e-3)


@pytest.mark.unit
def test_flat_geometry_by_hand() -> None:
    # A 3-4-5 case: h1 = 100 m, h2 = 200 m, d = 400 m:
    # r_0 = sqrt(400^2 + 100^2) = 412.3105626 m; r_12 = sqrt(400^2 + 300^2) = 500 m;
    # dr = 87.6894374 m; psi = atan(300/400) = 0.6435011 rad; d_1 = 400 * 100/300 = 133.33 m.
    g = flat_geometry(400.0, 100.0, 200.0)
    assert float(g.direct_m) == pytest.approx(math.sqrt(170_000.0), abs=1e-9)
    assert float(g.reflected_m) == pytest.approx(500.0, abs=1e-9)
    assert float(g.path_difference_m) == pytest.approx(500.0 - math.sqrt(170_000.0), abs=1e-9)
    assert float(g.grazing_rad) == pytest.approx(math.atan2(3.0, 4.0), abs=1e-15)
    assert float(g.reflection_distance_m) == pytest.approx(400.0 / 3.0, abs=1e-9)
    # Swapping the terminals moves the reflection point, not the rays.
    s = flat_geometry(400.0, 200.0, 100.0)
    assert float(s.reflection_distance_m) == pytest.approx(800.0 / 3.0, abs=1e-9)
    assert float(s.path_difference_m) == pytest.approx(float(g.path_difference_m), abs=1e-12)


@pytest.mark.unit
def test_curvature_phase_error_by_hand() -> None:
    # Equal heights h = 50 m, d = 20 km, a_e = 8 500 km, 1 GHz: d_1 = d_2 = 10 km, so
    # h' = 50 - 1e8 / 1.7e7 = 44.1176471 m. dr = 4 h1 h2 / (r_0 + r_12) with r_0 = d:
    # flat 4*2500/(20000 + sqrt(20000^2 + 100^2)) = 0.2499992 m;
    # curved 4*44.1176^2/(20000 + sqrt(20000^2 + 88.235^2)) = 0.1946362 m.
    # Phase change k |0.2499992 - 0.1946362| with k = 2 pi / 0.299792458 = 20.958450 rad/m.
    err, hidden = curvature_phase_error_rad(20e3, 50.0, 50.0, 8.5e6, 1e9)
    hp = 50.0 - 1e8 / 1.7e7
    flat = 4 * 2500.0 / (20e3 + math.hypot(20e3, 100.0))
    curved = 4 * hp * hp / (20e3 + math.hypot(20e3, 2 * hp))
    k = 2 * math.pi * 1e9 / C
    assert float(err) == pytest.approx(k * abs(flat - curved), rel=1e-12)
    assert float(err) == pytest.approx(1.1603, abs=1e-3)
    assert not bool(hidden)
    # 40 km at 50 m: 50 - 4e8 / 1.7e7 = 26.5 m still visible; 70 km: 50 - 1.225e9/1.7e7 < 0.
    assert not bool(curvature_phase_error_rad(40e3, 50.0, 50.0, 8.5e6, 1e9)[1])
    assert bool(curvature_phase_error_rad(70e3, 50.0, 50.0, 8.5e6, 1e9)[1])


@pytest.mark.unit
def test_gains_along_the_reflected_ray_scale_its_amplitude() -> None:
    # rho = (r_0 / r_12) (g_r / g_d). Choosing g_r / g_d = r_12 / r_0 with Gamma = -1 at a
    # whole-wavelength path difference makes the rays cancel: the loss is infinite in exact
    # arithmetic; in float64 the phase 101 pi carries ~1e-14 rad of round-off, which leaves
    # |1 + rho e^{j phase}| ~ 1e-14, a loss near 280 dB. 200 dB marks "cancelled".
    h1, h2, f_hz = 30.0, 300.0, 1.35e9
    lam = C / f_hz
    dn = _null_distance(50 * lam, h1, h2)
    g = flat_geometry(dn, h1, h2)
    cancel = float(g.reflected_m / g.direct_m)
    assert float(combine_db(g, f_hz, np.array(1.0), np.array(math.pi), cancel)) > 200.0
    # Halving the reflected field gain changes the answer, and a weaker reflected ray
    # gives less loss at a null; a stronger one at an addition point gives more gain.
    half = float(combine_db(g, f_hz, np.array(1.0), np.array(math.pi), 0.5))
    full = float(combine_db(g, f_hz, np.array(1.0), np.array(math.pi), 1.0))
    assert 0.0 < half < full
    # Signed: where the rays add, the term is a gain (negative loss), at most 6.02 dB.
    da = _null_distance(50.5 * lam, h1, h2)
    add = float(combine_db(flat_geometry(da, h1, h2), f_hz, np.array(1.0), np.array(math.pi), 1.0))
    assert -20.0 * math.log10(2.0) < add < 0.0


@pytest.mark.unit
def test_two_ray_loss_uses_the_ground_coefficient() -> None:
    # two_ray_loss_db = combine_db with (R_g, phi_g) from the ground; at a near-grazing
    # geometry over sea water both are close to the perfect reflector.
    g = flat_geometry(10e3, 10.0, 20.0)
    r_g, phi_g = reflection_coefficient(g.grazing_rad, 1e9, 80.0, 5.0, "horizontal")
    a = two_ray_loss_db(g, 1e9, 80.0, 5.0, "horizontal", 1.0)
    assert float(a) == float(combine_db(g, 1e9, r_g, phi_g, 1.0))
    v = two_ray_loss_db(g, 1e9, 80.0, 5.0, "vertical", 1.0)
    assert abs(float(a) - float(v)) > 0.01  # the polarisation matters
