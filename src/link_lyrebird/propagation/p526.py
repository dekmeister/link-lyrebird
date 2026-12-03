"""ITU-R P.526-16 diffraction (decision 0017).

Recommendation ITU-R P.526-16 (11/2025), "Propagation by diffraction",
reference_data/itu/R-REC-P.526-16.pdf (SHA-256 in docs/reference-data.md).
Every formula below cites its equation number in that text; local names keep
the Recommendation's symbols where they differ.

Contents:

- Section 2.7: Fresnel integrals by the Boersma coefficients (eqs 8a, 8b, 9).
- Section 4.1: the single knife-edge loss J(nu), exactly (eq. 30) and by the
  approximation the text gives for nu > -0.78 (eq. 31).
- Section 3.1.1: smooth-Earth diffraction, first residue term (eqs 11a to 18).
- Section 3.2: spherical-Earth diffraction loss for any distance at 10 MHz and
  above (eqs 21 to 25).
- Section 4.5: the general terrestrial path method (Bullington, eqs 49 to 57;
  complete method, eqs 58 to 66).

Units follow the text equation by equation: section 3.1.1 is in the
"practical units" of eqs 11a, 14a and 15a (a_e and d in km, h in m, f in
MHz); section 3.2 in self-consistent SI units; section 4.5 with distances in
km, heights in m above sea level, C_e in km^-1 and lambda in m. Every
function takes SI arguments and converts at its top.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

from link_lyrebird.geometry.clearance import clearance
from link_lyrebird.propagation.model import Envelope, ModelResult, Parameters, PathInputs, Range

FloatArray = npt.NDArray[np.float64]

SPEED_OF_LIGHT_M_S = 299_792_458.0

STANDARD = "ITU-R P.526-16 (11/2025), sections 3.1.1, 3.2, 4.1 and 4.5"

# --------------------------------------------------------------------------
# Section 2.7: Fresnel integrals
# --------------------------------------------------------------------------

# Boersma coefficients a_n, b_n, c_n, d_n, P.526-16 section 2.7 (after eq. 9).
_A = (
    +1.595769140, -0.000001702, -6.808568854, -0.000576361, +6.920691902, -0.016898657,
    -3.050485660, -0.075752419, +0.850663781, -0.025639041, -0.150230960, +0.034404779,
)  # fmt: skip
_B = (
    -0.000000033, +4.255387524, -0.000092810, -7.780020400, -0.009520895, +5.075161298,
    -0.138341947, -1.363729124, -0.403349276, +0.702222016, -0.216195929, +0.019547031,
)  # fmt: skip
_C = (
    +0.000000000, -0.024933975, +0.000003936, +0.005770956, +0.000689892, -0.009497136,
    +0.011948809, -0.006748873, +0.000246420, +0.002102967, -0.001217930, +0.000233939,
)  # fmt: skip
_D = (
    +0.199471140, +0.000000023, -0.009351341, +0.000023006, +0.004851466, +0.001903218,
    -0.017122914, +0.029064067, -0.027928955, +0.016497308, -0.005598515, +0.000838386,
)  # fmt: skip


def fresnel_cs(nu: float) -> tuple[float, float]:
    """C(nu), S(nu): the Fresnel cosine and sine integrals (eqs 7a, 7b) by eqs 8 to 10.

    F_c(nu) = C + jS (eq. 6). With x = 0.5 pi nu^2 (eq. 9):
    eq. 8a for 0 <= x < 4: F_c = exp(jx) sqrt(x/4) sum (a_n - j b_n)(x/4)^n;
    eq. 8b for x >= 4: F_c = (1 + j)/2 + exp(jx) sqrt(4/x) sum (c_n - j d_n)(4/x)^n.
    Negative nu by eqs 10a and 10b: C(-nu) = -C(nu), S(-nu) = -S(nu).
    """
    sign = -1.0 if nu < 0 else 1.0
    v = abs(nu)
    x = 0.5 * math.pi * v * v  # eq. 9
    if x < 4.0:
        t = x / 4.0
        s = complex(0.0, 0.0)
        for n in range(11, -1, -1):
            s = s * t + complex(_A[n], -_B[n])
        fc = complex(math.cos(x), math.sin(x)) * math.sqrt(t) * s  # eq. 8a
    else:
        t = 4.0 / x
        s = complex(0.0, 0.0)
        for n in range(11, -1, -1):
            s = s * t + complex(_C[n], -_D[n])
        fc = complex(0.5, 0.5) + complex(math.cos(x), math.sin(x)) * math.sqrt(t) * s  # eq. 8b
    return sign * fc.real, sign * fc.imag


# --------------------------------------------------------------------------
# Section 4.1: single knife edge
# --------------------------------------------------------------------------

J_APPROX_LOWER_NU = -0.78
"""Eq. 31 is given for nu greater than -0.78; eq. 52 sets J to 0 at or below it."""


def knife_edge_loss_db(nu: float) -> float:
    """J(nu), dB, from the Fresnel integrals (eq. 30).

    J = -20 log10( sqrt([1 - C - S]^2 + [C - S]^2) / 2 ). At nu = 0,
    C = S = 0, so J = -20 log10(1/2) = 6.0206 dB.
    """
    c, s = fresnel_cs(nu)
    return -20.0 * math.log10(math.sqrt((1.0 - c - s) ** 2 + (c - s) ** 2) / 2.0)


def knife_edge_loss_approx_db(nu: float) -> float:
    """J(nu), dB, by eq. 31: 6.9 + 20 log10( sqrt((nu - 0.1)^2 + 1) + nu - 0.1 ).

    Valid for nu > -0.78 (section 4.1). Below that the Recommendation's eq. 52
    sets the loss to zero; this function returns NaN there rather than a value
    outside its range (use :func:`bullington_j_db` for the eq. 52 rule).
    """
    if not nu > J_APPROX_LOWER_NU:
        return math.nan
    return 6.9 + 20.0 * math.log10(math.sqrt((nu - 0.1) ** 2 + 1.0) + nu - 0.1)


def bullington_j_db(nu: float) -> float:
    """J as section 4.5 uses it: eq. 31 for nu > -0.78, and zero otherwise (eq. 52)."""
    return knife_edge_loss_approx_db(nu) if nu > J_APPROX_LOWER_NU else 0.0


K_NU_DB = 20.0 / math.log(10.0)
"""Slope of J at nu = 0 from eq. 30, dB per unit nu: 20 / ln 10 = 8.686 (decision 0017).

With u = (1 - C - S)^2 + (C - S)^2, J = -10 log10(u / 4). At nu = 0, C = S = 0 and
dC/dnu = cos(0) = 1, dS/dnu = sin(0) = 0 (eqs 7a, 7b), so du/dnu = -2 and u = 1:
dJ/dnu = -(10 / ln 10) (du/dnu) / u = 20 / ln 10. Used for the terrain
analysis-step limit of decision 0011.
"""


# --------------------------------------------------------------------------
# Section 3.1.1: smooth-Earth diffraction, first term of the residue series
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Ground:
    """Electrical characteristics of the ground (section 3.1.1.1) and polarisation.

    ``permittivity``: effective relative permittivity epsilon (dimensionless);
    ``conductivity_s_per_m``: effective conductivity sigma, S/m;
    ``polarisation``: "horizontal" or "vertical".
    """

    permittivity: float
    conductivity_s_per_m: float
    polarisation: str


def surface_admittance(ground: Ground, effective_radius_m: float, frequency_hz: float) -> float:
    """Normalised surface admittance K (eq. 11a horizontal, eq. 12a vertical).

    K_H = 0.36 (a_e f)^(-1/3) [(eps - 1)^2 + (18 000 sigma / f)^2]^(-1/4),
    K_V = K_H [eps^2 + (18 000 sigma / f)^2]^(1/2), a_e in km, f in MHz.
    """
    ae_km = effective_radius_m / 1000.0
    f_mhz = frequency_hz / 1e6
    eps, sigma = ground.permittivity, ground.conductivity_s_per_m
    x = 18_000.0 * sigma / f_mhz
    k_h = 0.36 * math.pow(ae_km * f_mhz, -1.0 / 3.0) * math.pow((eps - 1.0) ** 2 + x**2, -0.25)
    if ground.polarisation == "horizontal":
        return k_h
    if ground.polarisation == "vertical":
        return k_h * math.sqrt(eps**2 + x**2)
    raise ValueError(
        f"polarisation must be 'horizontal' or 'vertical', got {ground.polarisation!r}"
    )


def beta(k: float) -> float:
    """beta = (1 + 1.6 K^2 + 0.67 K^4) / (1 + 4.5 K^2 + 1.53 K^4) (eq. 16)."""
    k2 = k * k
    return (1.0 + 1.6 * k2 + 0.67 * k2 * k2) / (1.0 + 4.5 * k2 + 1.53 * k2 * k2)


def _distance_term_db(x: float) -> float:
    """F(X), dB (eqs 17a, 17b)."""
    if x >= 1.6:
        return 11.0 + 10.0 * math.log10(x) - 17.6 * x  # eq. 17a
    return -20.0 * math.log10(x) - 5.6488 * math.pow(x, 1.425)  # eq. 17b


def _height_gain_db(y: float, b: float, k: float) -> float:
    """G(Y), dB (eqs 18, 18a, 18b), with the floor 2 + 20 log10 K."""
    big_b = b * y  # eq. 18b
    if big_b > 2.0:
        g = 17.6 * math.sqrt(big_b - 1.1) - 5.0 * math.log10(big_b - 1.1) - 8.0  # eq. 18
    else:
        g = 20.0 * math.log10(big_b + 0.1 * big_b**3)  # eq. 18a
    floor = 2.0 + 20.0 * math.log10(k)
    return max(g, floor)


def smooth_earth_field_db(
    distance_m: float,
    h1_m: float,
    h2_m: float,
    effective_radius_m: float,
    frequency_hz: float,
    ground: Ground,
) -> float:
    """20 log10(E / E0) = F(X) + G(Y1) + G(Y2), dB (eq. 13); usually negative.

    X = 2.188 beta f^(1/3) a_e^(-2/3) d (eq. 14a), Y = 9.575e-3 beta f^(2/3)
    a_e^(-1/3) h (eq. 15a), with d and a_e in km, h in m, f in MHz. K and beta
    are computed for ``effective_radius_m`` (eqs 11a, 12a, 16).
    """
    k = surface_admittance(ground, effective_radius_m, frequency_hz)
    b = beta(k)
    f_mhz = frequency_hz / 1e6
    ae_km = effective_radius_m / 1000.0
    d_km = distance_m / 1000.0
    x = 2.188 * b * f_mhz ** (1.0 / 3.0) * ae_km ** (-2.0 / 3.0) * d_km  # eq. 14a
    y_scale = 9.575e-3 * b * f_mhz ** (2.0 / 3.0) * ae_km ** (-1.0 / 3.0)  # eq. 15a
    return (
        _distance_term_db(x)
        + _height_gain_db(y_scale * h1_m, b, k)
        + _height_gain_db(y_scale * h2_m, b, k)
    )


# --------------------------------------------------------------------------
# Section 3.2: spherical-Earth diffraction loss for any distance
# --------------------------------------------------------------------------


def spherical_earth_loss_db(
    distance_m: float,
    h1_m: float,
    h2_m: float,
    effective_radius_m: float,
    frequency_hz: float,
    ground: Ground,
) -> float:
    """Diffraction loss over a smooth spherical Earth, dB (section 3.2, eqs 21 to 25).

    Self-consistent SI units; ``h1_m`` and ``h2_m`` are the antenna heights above
    the smooth surface (section 4.5 passes h_ts' and h_rs', eqs 65a and 65b).
    """
    d, ae = distance_m, effective_radius_m
    lam = SPEED_OF_LIGHT_M_S / frequency_hz
    d_los = math.sqrt(2.0 * ae) * (math.sqrt(h1_m) + math.sqrt(h2_m))  # eq. 21
    if d >= d_los:
        return -smooth_earth_field_db(d, h1_m, h2_m, ae, frequency_hz, ground)
    c = (h1_m - h2_m) / (h1_m + h2_m)  # eq. 22d
    m = d * d / (4.0 * ae * (h1_m + h2_m))  # eq. 22e
    b = (
        2.0
        * math.sqrt((m + 1.0) / (3.0 * m))
        * math.cos(math.pi / 3.0 + math.acos(1.5 * c * math.sqrt(3.0 * m / (m + 1.0) ** 3)) / 3.0)
    )  # eq. 22c
    d1 = 0.5 * d * (1.0 + b)  # eq. 22a
    d2 = d - d1  # eq. 22b
    h = ((h1_m - d1 * d1 / (2.0 * ae)) * d2 + (h2_m - d2 * d2 / (2.0 * ae)) * d1) / d  # eq. 22
    h_req = 0.552 * math.sqrt(d1 * d2 * lam / d)  # eq. 23
    if h > h_req:
        return 0.0
    aem = 0.5 * (d / (math.sqrt(h1_m) + math.sqrt(h2_m))) ** 2  # eq. 24
    a_h = -smooth_earth_field_db(d, h1_m, h2_m, aem, frequency_hz, ground)
    if a_h < 0.0:
        return 0.0
    return (1.0 - h / h_req) * a_h  # eq. 25


# --------------------------------------------------------------------------
# Section 4.5: general terrestrial path
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Bullington:
    """Result of the section 4.5.1 Bullington calculation."""

    loss_db: float
    """L_b (eq. 57)."""
    knife_edge_db: float
    """L_uc (eq. 52 or 56)."""
    nu: float
    """nu_max (eq. 51, line of sight) or nu_b (eq. 55, trans-horizon)."""
    trans_horizon: bool
    """Case 2 (S_tim >= S_tr)."""
    distance_m: float
    """Distance of the Bullington point (or the point of nu_max) from the transmitter."""


def bullington(
    distance_m: FloatArray,
    height_m: FloatArray,
    hts_m: float,
    hrs_m: float,
    effective_radius_m: float,
    frequency_hz: float,
) -> Bullington:
    """Bullington diffraction loss of a profile (section 4.5.1, eqs 49 to 57).

    ``distance_m``: d_i from the transmitter (first point 0, last point d);
    ``height_m``: h_i above sea level; ``hts_m``, ``hrs_m``: antenna heights
    above sea level. Converted here to km for distances and km^-1 for
    C_e = 1 / r_e, as the text requires.
    """
    d_i = np.asarray(distance_m, dtype=np.float64) / 1000.0
    h_i = np.asarray(height_m, dtype=np.float64)
    d = float(d_i[-1])
    ce = 1000.0 / effective_radius_m  # C_e, km^-1
    lam = SPEED_OF_LIGHT_M_S / frequency_hz
    di, hi = d_i[1:-1], h_i[1:-1]  # profile index i = 2 .. n - 1
    s_tr = (hrs_m - hts_m) / d  # eq. 50
    if di.size == 0:
        luc = 0.0
        return Bullington(_eq57(luc, d), luc, -math.inf, False, math.nan)
    bulged = hi + 500.0 * ce * di * (d - di)
    s_tim = float(np.max((bulged - hts_m) / di))  # eq. 49
    if s_tim < s_tr:
        # Case 1: line of sight.
        nu_i = (bulged - (hts_m * (d - di) + hrs_m * di) / d) * np.sqrt(
            0.002 * d / (lam * di * (d - di))
        )  # eq. 51
        j = int(np.argmax(nu_i))
        nu = float(nu_i[j])
        luc = bullington_j_db(nu)  # eq. 52
        return Bullington(_eq57(luc, d), luc, nu, False, float(di[j]) * 1000.0)
    # Case 2: trans-horizon.
    s_rim = float(np.max((bulged - hrs_m) / (d - di)))  # eq. 53
    db = (hrs_m - hts_m + s_rim * d) / (s_tim + s_rim)  # eq. 54
    nu = (hts_m + s_tim * db - (hts_m * (d - db) + hrs_m * db) / d) * math.sqrt(
        0.002 * d / (lam * db * (d - db))
    )  # eq. 55
    luc = bullington_j_db(nu)  # eq. 56 (J as for eq. 52)
    return Bullington(_eq57(luc, d), luc, nu, True, db * 1000.0)


def _eq57(luc_db: float, d_km: float) -> float:
    """L_b = L_uc + [1 - exp(-L_uc / 6)] (10 + 0.02 d), d in km (eq. 57)."""
    return luc_db + (1.0 - math.exp(-luc_db / 6.0)) * (10.0 + 0.02 * d_km)


@dataclass(frozen=True)
class GeneralPath:
    """Result of the section 4.5.2 complete method (eq. 66) and its parts."""

    loss_db: float
    """L = L_ba + max(L_sph - L_bs, 0) (eq. 66)."""
    actual: Bullington
    """L_ba: Bullington over the actual profile."""
    smooth: Bullington
    """L_bs: Bullington over the zero-height profile with h_ts', h_rs' (eqs 64a, 64b)."""
    spherical_db: float
    """L_sph: section 3.2 loss for d with h_1 = h_ts', h_2 = h_rs' (eqs 65a, 65b)."""
    hts_eff_m: float
    hrs_eff_m: float


def fitted_surface(
    distance_m: FloatArray, height_m: FloatArray, hts_m: float, hrs_m: float
) -> tuple[float, float]:
    """Heights h_st, h_sr of the smooth surface fitted to a profile (section 4.5.2, eqs 58 to 63).

    Metres above sea level at the transmit and receive ends. Arguments as for
    :func:`bullington`. The antennas' effective heights are h_ts - h_st and
    h_rs - h_sr (eqs 64a, 64b); eqs 63a to 63d keep each surface height at or
    below the terrain under its antenna.
    """
    d_i = np.asarray(distance_m, dtype=np.float64) / 1000.0  # km
    h_i = np.asarray(height_m, dtype=np.float64)
    d = float(d_i[-1])
    dd = d_i[1:] - d_i[:-1]
    v1 = float(np.sum(dd * (h_i[1:] + h_i[:-1])))  # eq. 58
    v2 = float(
        np.sum(dd * (h_i[1:] * (2.0 * d_i[1:] + d_i[:-1]) + h_i[:-1] * (d_i[1:] + 2.0 * d_i[:-1])))
    )  # eq. 59
    hstip = (2.0 * v1 * d - v2) / d**2  # eq. 60a
    hsrip = (v2 - v1 * d) / d**2  # eq. 60b
    di, hi = d_i[1:-1], h_i[1:-1]
    if di.size:
        hobi = hi - (hts_m * (d - di) + hrs_m * di) / d  # eq. 61d
        hobs = float(np.max(hobi))  # eq. 61a
        aobt = float(np.max(hobi / di))  # eq. 61b
        aobr = float(np.max(hobi / (d - di)))  # eq. 61c
    else:
        hobs, aobt, aobr = -math.inf, 0.0, 0.0
    if hobs <= 0.0:
        hstp, hsrp = hstip, hsrip  # eqs 62a, 62b
    else:
        gt = aobt / (aobt + aobr)  # eq. 62e
        gr = aobr / (aobt + aobr)  # eq. 62f
        hstp = hstip - hobs * gt  # eq. 62c
        hsrp = hsrip - hobs * gr  # eq. 62d
    h1, hn = float(h_i[0]), float(h_i[-1])
    hst = h1 if hstp > h1 else hstp  # eqs 63a, 63b
    hsr = hn if hsrp > hn else hsrp  # eqs 63c, 63d
    return hst, hsr


def general_path_loss(
    distance_m: FloatArray,
    height_m: FloatArray,
    hts_m: float,
    hrs_m: float,
    effective_radius_m: float,
    frequency_hz: float,
    ground: Ground,
) -> GeneralPath:
    """Diffraction loss for a general terrestrial path (section 4.5.2, eqs 58 to 66).

    Arguments as for :func:`bullington`; heights above sea level.
    """
    actual = bullington(distance_m, height_m, hts_m, hrs_m, effective_radius_m, frequency_hz)
    h_i = np.asarray(height_m, dtype=np.float64)
    d = float(distance_m[-1]) / 1000.0
    hst, hsr = fitted_surface(distance_m, height_m, hts_m, hrs_m)
    hts_eff = hts_m - hst  # eq. 64a
    hrs_eff = hrs_m - hsr  # eq. 64b
    smooth = bullington(
        distance_m, np.zeros_like(h_i), hts_eff, hrs_eff, effective_radius_m, frequency_hz
    )
    l_sph = spherical_earth_loss_db(
        d * 1000.0, hts_eff, hrs_eff, effective_radius_m, frequency_hz, ground
    )  # eqs 65a, 65b
    loss = actual.loss_db + max(l_sph - smooth.loss_db, 0.0)  # eq. 66
    return GeneralPath(loss, actual, smooth, l_sph, hts_eff, hrs_eff)


# --------------------------------------------------------------------------
# The composite additive model (decision 0017)
# --------------------------------------------------------------------------

MODEL_ID = "itu_p526_obstacles"
IMPLEMENTATION = "link-lyrebird, implemented from the text of ITU-R P.526-16 (decision 0017)"
MAX_DIFFRACTION_ANGLE_RAD = 0.2
"""Section 4.1: the angle of diffraction "is assumed to be less than about 0.2 rad"."""


class P526Obstacles:
    """Terrain and building excess over the profile's fitted smooth surface (decisions 0017, 0019).

    Decision 0017 (option A) as amended by decision 0019:

    - P.528 is given the antennas' heights above the smooth surface fitted to
      the profile, h_ts - h_st and h_rs - h_sr (P.526-16 eqs 58 to 64), through
      :meth:`primary_heights`, instead of heights above sea level.
    - A_terrain = max(L_526(actual profile) - L_526(reference profile), 0), each
      L_526 by section 4.5 (eq. 66) with the same terminal heights above sea
      level, frequency, effective Earth radius and ground. The reference
      profile is that fitted surface (a straight line from h_st to h_sr), the
      smooth Earth P.528 is now told about, so the curvature P.528 already
      contains is not counted twice. A profile at 0 m (sea level) gives the
      original sea-level reference.
    - When P.528's mode is troposcatter, A_terrain is 0: diffraction does not
      limit troposcatter, and adding it gave unbounded losses (decision 0019).
      The step is flagged ``terrain_not_applied_troposcatter`` if the terrain
      obstructs.

    Allowed with P.528 only.

    Flags (prefixed with the model identifier by the pipeline):

    - ``composite``: every result; the combination is not a standard model.
    - ``terrain_not_applied_troposcatter``: P.528 is in troposcatter mode and
      the path is obstructed, so the terrain was not modelled (decision 0019).
    - ``terrain_missing``: the profile crosses nodata or leaves the DEM; the
      result is NaN (design doc 7.1).
    - ``obstructed``: clearance below 0.6 F1 at the worst obstacle (design
      doc 7.3), from the tool's own line-of-sight test.
    - ``diffraction_angle_large``: the Bullington point's angle of diffraction
      exceeds about 0.2 rad (section 4.1), so the knife-edge geometry is
      outside its stated assumption (decision 0017, limit 3).

    Envelope: 30 MHz upward (section 4: "mainly to VHF and shorter waves
    (f > 30 MHz)"; section 3.2 needs 10 MHz and above). The text read states no
    upper frequency, height or distance limit, so none is declared.
    """

    id = MODEL_ID
    standard = STANDARD
    kind: Literal["primary", "additive"] = "additive"
    needs_profile = True
    handles_curvature = True
    """Eqs 49 to 55 add 500 C_e d_i (d - d_i) themselves; the profile must be raw."""
    height_reference: Literal["ellipsoidal", "msl"] = "msl"
    slow = True
    allowed_primaries = frozenset({"itu_p528"})

    def __init__(self) -> None:
        self.envelope = Envelope(
            source="ITU-R P.526-16 section 4 (f > 30 MHz) and section 3.2 (10 MHz and above)",
            frequency_hz=Range(30e6, math.inf),
        )
        self.parameters = Parameters(
            required=frozenset(
                {"polarisation", "msl_datum", "ground_permittivity", "ground_conductivity"}
            )
        )

    @property
    def implementation(self) -> str:
        return IMPLEMENTATION

    def primary_heights(self, path: PathInputs) -> tuple[float, float]:
        """Heights to give the primary model: above the fitted surface (decision 0019).

        h_ts - h_st and h_rs - h_sr (P.526-16 eqs 58 to 64) from the profile in
        heights above sea level and the antennas' heights above sea level.
        NaN for both if the profile is incomplete (no terrain, no result).
        """
        profile = path.profile
        if profile is None:
            raise ValueError(f"{MODEL_ID} needs a profile")
        if not profile.complete:
            return math.nan, math.nan
        hts, hrs = path.heights_m
        hst, hsr = fitted_surface(profile.distance_m, profile.msl_m, hts, hrs)
        return hts - hst, hrs - hsr

    def evaluate(self, path: PathInputs) -> ModelResult:
        flags = {"composite"}
        profile = path.profile
        if profile is None or path.effective_radius_m is None:
            raise ValueError(f"{MODEL_ID} needs a profile and an effective Earth radius")
        if not profile.complete:
            return ModelResult(math.nan, flags=frozenset(flags | {"terrain_missing"}))
        assert path.polarisation is not None
        assert path.ground_permittivity is not None
        assert path.ground_conductivity_s_per_m is not None
        ground = Ground(
            path.ground_permittivity, path.ground_conductivity_s_per_m, path.polarisation
        )
        hts, hrs = path.heights_m
        ae, f = path.effective_radius_m, path.frequency_hz
        heights = profile.msl_m
        actual = general_path_loss(profile.distance_m, heights, hts, hrs, ae, f, ground)
        hst, hsr = fitted_surface(profile.distance_m, heights, hts, hrs)
        surface = hst + (hsr - hst) * profile.distance_m / profile.length_m
        reference = general_path_loss(profile.distance_m, surface, hts, hrs, ae, f, ground)
        excess = max(actual.loss_db - reference.loss_db, 0.0)
        clear = clearance(profile.distance_m, heights, hts, hrs, f, ae)
        if clear.obstructed:
            flags.add("obstructed")
        if path.primary_mode == "troposcatter":
            excess = 0.0
            if clear.obstructed:
                flags.add("terrain_not_applied_troposcatter")
        bull = actual.actual
        theta = _diffraction_angle_rad(profile.distance_m, heights, hts, hrs, ae)
        if theta > MAX_DIFFRACTION_ANGLE_RAD:
            flags.add("diffraction_angle_large")
        components = {"p526_actual_db": actual.loss_db, "p526_reference_db": reference.loss_db}
        diagnostics = {
            "fitted_surface_tx_m": hst,
            "fitted_surface_rx_m": hsr,
            "bullington_nu": bull.nu,
            "bullington_distance_m": bull.distance_m,
            "clearance_fraction": clear.worst_fraction,
            "clearance_m": clear.worst_clearance_m,
            "fresnel_radius_m": clear.worst_fresnel_radius_m,
            "diffraction_angle_rad": theta,
        }
        return ModelResult(
            excess, components_db=components, flags=frozenset(flags), diagnostics=diagnostics
        )


def _diffraction_angle_rad(
    distance_m: FloatArray, height_m: FloatArray, hts_m: float, hrs_m: float, ae_m: float
) -> float:
    """Angle of diffraction at the Bullington point, radians (small angles).

    In the frame of section 4.5.1 (slopes in m/km relative to the sea-level
    baseline), the transmitter's horizon ray is y = h_ts + S_tim x (eq. 49) and
    the receiver's is y = h_rs + S_rim (d - x) (eq. 53), whose slope is -S_rim.
    The deflection between them is (S_tim + S_rim) / 1000 rad. On a
    line-of-sight path (S_tim < S_tr) it is not positive.
    """
    d_i = distance_m / 1000.0
    d = float(d_i[-1])
    di, hi = d_i[1:-1], height_m[1:-1]
    if di.size == 0:
        return -math.inf
    bulged = hi + 500.0 * di * (d - di) / (ae_m / 1000.0)
    s_tim = float(np.max((bulged - hts_m) / di))
    s_rim = float(np.max((bulged - hrs_m) / (d - di)))
    return (s_tim + s_rim) / 1000.0
