"""Two-ray ground reflection over a flat surface, at the fast rate (decision 0021).

The received field is the direct ray plus one ray reflected from a smooth,
flat surface at a stated height above mean sea level. Relative to free space
along the direct ray, the loss this adds is::

    A_2ray = -20 log10 | 1 + rho R_g exp(j (phi_g + 2 pi dr / lambda)) |     (dB)

- ``R_g``, ``phi_g``: magnitude and phase of the ground reflection
  coefficient, from Recommendation ITU-R P.528-5 (09/2021) Annex 2 section 9,
  eqs (67) to (77), for horizontal or vertical linear polarisation, with the
  scenario's relative permittivity and conductivity in place of the "average
  ground" values the Recommendation assumes. Their phase convention is the
  one P.528-5 combines with the path phase in eq. (62),
  phi_Tg = 2 pi dr / lambda + phi_g.
- ``dr``: the reflected ray's extra length, dr = r_12 - r_0, computed as
  4 h_1 h_2 / (r_0 + r_12) (the flat-Earth case of P.528-5 eq. (52), which
  avoids the cancellation of the plain difference).
- ``rho = (r_0 / r_12) (g_r / g_d)``: the ratio of the reflected ray's free-space
  amplitude to the direct ray's (spreading over the longer path; the ray length
  factor of P.528-5 eq. (60) without its cap at 1, which cannot bind on a flat
  surface where r_12 >= r_0), times the ratio of the two antennas' field gains
  along the reflected ray to those along the direct ray. Field gain ratio
  g_r / g_d = 10^((G_t,r + G_r,r - G_t,d - G_r,d) / 20) with the gains in dBi.

Flat-Earth geometry (first principles): terminals at heights h_1, h_2 above
the surface, ground distance d between them::

    r_0  = sqrt(d^2 + (h_2 - h_1)^2)   direct ray
    r_12 = sqrt(d^2 + (h_1 + h_2)^2)   reflected ray (via the image of terminal 2)
    psi  = atan2(h_1 + h_2, d)          grazing angle at the reflection point
    d_1  = d h_1 / (h_1 + h_2)          ground distance from terminal 1 to it

A_2ray is signed: it is negative (a gain, at most -20 log10(1 + rho R_g)) where
the rays add and positive where they cancel. Where they cancel exactly the loss
is infinite and the pipeline stores null (``two_ray_null``).

Earth curvature check. Over a spherical Earth of effective radius a_e the
surface below the reflection point is lower by d_i^2 / (2 a_e) at each
terminal's distance d_i from it, so the terminals' effective heights are
h_i' = h_i - d_i^2 / (2 a_e), with d_1 = d h_1 / (h_1 + h_2), d_2 = d - d_1 (the
flat-Earth split). A sample is flagged ``flat_earth`` when the phase of dr
changes by more than FLAT_EARTH_PHASE_BOUND_RAD between the flat and
effective heights, or when an effective height is not positive (the
reflection point is beyond a terminal's horizon). It is still computed: the
envelope policy computes and flags (design doc 10.2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

from link_lyrebird.propagation.model import (
    Envelope,
    HeightReference,
    ModelResult,
    Parameters,
    PathInputs,
)

FloatArray = npt.NDArray[np.float64]

MODEL_ID = "two_ray"
STANDARD = (
    "Two-ray ground reflection over a flat surface (first principles); ground reflection "
    "coefficient from ITU-R P.528-5 (09/2021) Annex 2 section 9, eqs (67) to (77)"
)
IMPLEMENTATION = "link-lyrebird two_ray, flat Earth with antenna gains toward the reflection point"
SPEED_OF_LIGHT_M_PER_S = 299_792_458.0
FLAT_EARTH_PHASE_BOUND_RAD = math.pi / 8.0
"""Largest change in the phase of dr, flat against effective heights, before a sample is
flagged (decision 0021: a proposal open to the owner's review). pi/8 is an eighth of
the half-turn that moves a sample from a peak to a null."""

FLAG_TEXTS: dict[str, str] = {
    "two_ray_flat_earth": "two-ray: the Earth's curvature changes the reflected ray's phase by "
    "more than pi/8 rad, or the reflection point is beyond a terminal's horizon; the flat-Earth "
    "result is approximate (decision 0021)",
    "two_ray_null": "two-ray: the direct and reflected rays cancel exactly; the loss is "
    "infinite and stored as null",
    "two_ray_below_surface": "two-ray: an antenna is at or below the reflecting surface; no result",
    "two_ray_polarisation_unsupported": "two-ray: an antenna is circularly polarised; only "
    "horizontal and vertical linear reflection is modelled, so no result (decision 0021)",
}


def reflection_coefficient(
    psi_rad: npt.ArrayLike,
    frequency_hz: float,
    permittivity: float,
    conductivity_s_per_m: float,
    polarisation: Literal["horizontal", "vertical"],
) -> tuple[FloatArray, FloatArray]:
    """Ground reflection coefficient (R_g, phi_g), ITU-R P.528-5 Annex 2 section 9.

    ``psi_rad``: grazing angle, 0 to pi/2 rad. ``permittivity``: relative
    permittivity epsilon_r (P.528-5 assumes 15). ``conductivity_s_per_m``:
    sigma in S/m (P.528-5 assumes 0.005). Returns R_g (magnitude, eq. 74) and
    phi_g (phase in rad, eq. 77).
    """
    psi = np.asarray(psi_rad, dtype=np.float64)
    f_mhz = frequency_hz / 1e6
    eps = permittivity
    s, c = np.sin(psi), np.cos(psi)
    x = 18_000.0 * conductivity_s_per_m / f_mhz  # eq. (67)
    y = eps - c**2  # eq. (68)
    t = np.sqrt(y**2 + x**2) + y  # eq. (69)
    p = np.sqrt(0.5 * t)  # eq. (70)
    q = x / (2.0 * p)  # eq. (71)
    pq = p**2 + q**2
    if polarisation == "horizontal":
        b = 1.0 / pq  # eq. (72)
        a = 2.0 * p / pq  # eq. (73)
        alpha = np.arctan2(-q, s - p)  # eq. (75)
        beta = np.arctan2(q, s + p)  # eq. (76)
    else:
        # eq. (72) prints the vertical numerator as "(eps + X^2)" with the exponent of
        # eps lost in typesetting; the NTIA reference code has pow(epsilon_r, 2), and only
        # eps^2 + X^2 = |epsilon_r - jX|^2 makes R_g the modulus of the Fresnel coefficient
        # (tests/propagation/test_two_ray.py checks this against the complex form).
        b = (eps**2 + x**2) / pq  # eq. (72)
        a = 2.0 * (p * eps + q * x) / pq  # eq. (73)
        # eq. (75) prints the vertical case as arctan2(eps sin(psi) - Q, eps sin(psi) - P),
        # and the ITU integral software and the NTIA P.528 code have the same. With
        # sqrt(epsilon_r - jX - cos^2 psi) = P - jQ (eqs 68 to 71), the vertical Fresnel
        # coefficient's numerator is (eps s - P) + j(Q - X s), so the phase that belongs
        # with the modulus of eq. (74) needs X sin(psi) - Q as the first argument; eq. (76)
        # already has the matching X sin(psi) + Q. link-lyrebird uses the corrected form
        # (decision 0021, an item for the owner's review); tests/propagation/test_two_ray.py
        # checks both polarisations against the complex Fresnel coefficients.
        alpha = np.arctan2(x * s - q, eps * s - p)  # eq. (75), corrected
        beta = np.arctan2(x * s + q, eps * s + p)  # eq. (76)
    r_g = np.sqrt((1.0 + b * s**2 - a * s) / (1.0 + b * s**2 + a * s))  # eq. (74)
    phi_g = alpha - beta  # eq. (77)
    return r_g, phi_g


@dataclass(frozen=True)
class FlatGeometry:
    """Flat-Earth two-ray geometry (see the module docstring); all lengths in metres."""

    direct_m: FloatArray
    """r_0."""
    reflected_m: FloatArray
    """r_12."""
    path_difference_m: FloatArray
    """dr = r_12 - r_0."""
    grazing_rad: FloatArray
    """psi."""
    reflection_distance_m: FloatArray
    """d_1: ground distance from terminal 1 to the reflection point."""


def flat_geometry(
    distance_m: npt.ArrayLike, h1_m: npt.ArrayLike, h2_m: npt.ArrayLike
) -> FlatGeometry:
    """Ray lengths, path difference, grazing angle and reflection point over a flat surface.

    ``distance_m``: ground distance d between the terminals. ``h1_m``, ``h2_m``:
    heights above the surface, both positive.
    """
    d = np.asarray(distance_m, dtype=np.float64)
    h1 = np.asarray(h1_m, dtype=np.float64)
    h2 = np.asarray(h2_m, dtype=np.float64)
    r0 = np.hypot(d, h2 - h1)
    r12 = np.hypot(d, h1 + h2)
    dr = 4.0 * h1 * h2 / (r0 + r12)  # r12^2 - r0^2 = 4 h1 h2
    psi = np.arctan2(h1 + h2, d)
    d1 = d * h1 / (h1 + h2)
    return FlatGeometry(r0, r12, dr, psi, d1)


def curvature_phase_error_rad(
    distance_m: npt.ArrayLike,
    h1_m: npt.ArrayLike,
    h2_m: npt.ArrayLike,
    effective_radius_m: float,
    frequency_hz: float,
) -> tuple[FloatArray, npt.NDArray[np.bool_]]:
    """Phase change of dr from flat to effective heights, rad; and where an effective
    height is not positive (the reflection point is beyond a horizon).

    h_i' = h_i - d_i^2 / (2 a_e), d_1 = d h_1 / (h_1 + h_2), d_2 = d - d_1.
    """
    d = np.asarray(distance_m, dtype=np.float64)
    h1 = np.asarray(h1_m, dtype=np.float64)
    h2 = np.asarray(h2_m, dtype=np.float64)
    d1 = d * h1 / (h1 + h2)
    d2 = d - d1
    h1e = h1 - d1**2 / (2.0 * effective_radius_m)
    h2e = h2 - d2**2 / (2.0 * effective_radius_m)
    hidden = ~((h1e > 0.0) & (h2e > 0.0))
    flat = flat_geometry(d, h1, h2).path_difference_m
    with np.errstate(invalid="ignore", divide="ignore"):  # d_1 is 0/0 where both are hidden
        curved = flat_geometry(d, np.maximum(h1e, 0.0), np.maximum(h2e, 0.0)).path_difference_m
    k = 2.0 * math.pi * frequency_hz / SPEED_OF_LIGHT_M_PER_S
    return k * np.abs(flat - curved), hidden


def two_ray_loss_db(
    geometry: FlatGeometry,
    frequency_hz: float,
    permittivity: float,
    conductivity_s_per_m: float,
    polarisation: Literal["horizontal", "vertical"],
    field_gain_ratio: npt.ArrayLike,
) -> FloatArray:
    """A_2ray in dB (signed; +inf where the rays cancel exactly). See the module docstring.

    ``field_gain_ratio``: g_r / g_d, the antennas' combined field gain along the
    reflected ray over that along the direct ray (1 for isotropic antennas).
    """
    r_g, phi_g = reflection_coefficient(
        geometry.grazing_rad, frequency_hz, permittivity, conductivity_s_per_m, polarisation
    )
    return combine_db(geometry, frequency_hz, r_g, phi_g, field_gain_ratio)


def combine_db(
    geometry: FlatGeometry,
    frequency_hz: float,
    r_g: npt.ArrayLike,
    phi_g: npt.ArrayLike,
    field_gain_ratio: npt.ArrayLike,
) -> FloatArray:
    """-20 log10 |1 + rho R_g exp(j (phi_g + 2 pi dr / lambda))| for a given coefficient.

    ``r_g``, ``phi_g``: the reflection coefficient in P.528-5's convention
    (R_g = 1, phi_g = pi is the perfect reflector, Gamma = -1).
    """
    wavelength = SPEED_OF_LIGHT_M_PER_S / frequency_hz
    rho = geometry.direct_m / geometry.reflected_m * np.asarray(field_gain_ratio, np.float64)
    r = np.asarray(r_g, dtype=np.float64)
    phi = np.asarray(phi_g, dtype=np.float64)
    phase = phi + 2.0 * math.pi * geometry.path_difference_m / wavelength  # P.528-5 eq. (62)
    total = 1.0 + rho * r * np.exp(1j * phase)
    power = total.real**2 + total.imag**2
    with np.errstate(divide="ignore"):
        loss: FloatArray = -10.0 * np.log10(power)
    return loss


class TwoRay:
    """Two-ray ground reflection: an additive model at the fast rate (decision 0021).

    The pipeline evaluates it at every fast sample with the antennas' gains
    toward the reflection point (``pipeline.fast_terms``), so it has no
    per-step ``evaluate``.
    """

    id = MODEL_ID
    standard = STANDARD
    kind: Literal["primary", "additive"] = "additive"
    envelope = Envelope(
        source="flat-Earth geometry: no fixed limits; samples are flagged two_ray_flat_earth "
        "where curvature matters (decision 0021)"
    )
    needs_profile = False
    handles_curvature = False
    parameters = Parameters(
        required=frozenset(
            {
                "polarisation",
                "msl_datum",
                "ground_permittivity",
                "ground_conductivity",
                "reflecting_surface_height",
            }
        )
    )
    allowed_primaries = frozenset({"itu_p525"})
    """P.528 and ITM already include the ground-reflected ray (decision 0021)."""
    slow = False

    @property
    def height_reference(self) -> HeightReference:
        return "msl"

    @property
    def implementation(self) -> str:
        return IMPLEMENTATION

    def evaluate(self, path: PathInputs) -> ModelResult:
        raise NotImplementedError(
            f"{MODEL_ID} is evaluated at the fast rate by the pipeline (pipeline.fast_terms), "
            "with the antennas' gains toward the reflection point"
        )
