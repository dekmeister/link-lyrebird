"""Two-ray ground reflection in the run pipeline (PLAN.md Stage 9; decision 0021).

Scenario: the ground station ``gcs`` (30 S 140 E, 215 m above the WGS 84
ellipsoid) and a moving platform ``uav1``, joined by P.525 plus two-ray; a
synthetic geoid with N = 20 m everywhere, so the reflecting surface at height
H above mean sea level is at H + 20 m above the ellipsoid. Expected values are
worked out here from the platforms' positions (re-read from the log the
scenario uses), the flat-Earth formulas of the module docstring of
``propagation.two_ray`` written out again, and the reflection coefficient,
which tests/propagation/test_two_ray.py checks against the Fresnel
coefficients.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import write_gtx
from synthetic.logs import Motion, sample_times_ns, straight_line
from synthetic.scenarios import GCS, write_link_scenario

from link_lyrebird.geometry import (
    ecef_to_geodetic,
    ecef_vector_to_ned,
    geodesic_direct,
    geodesic_inverse,
    geodetic_to_ecef,
)
from link_lyrebird.pipeline import compute_run
from link_lyrebird.propagation.two_ray import SPEED_OF_LIGHT_M_PER_S, reflection_coefficient
from link_lyrebird.scenario import ScenarioError, load_scenario

N_M = 20.0
F_HZ = 1.35e9
EPS, SIGMA = 80.0, 5.0  # sea water, a typical ITU-R P.527 value; any ground will do here


def _two_ray(surface_m: float = 0.0, model: str = "two_ray") -> str:
    return (
        "      additional:\n"
        f"        - {{model: {model}, polarisation: vertical, msl_datum: EGM96,\n"
        f"           ground_permittivity: {EPS}, ground_conductivity: {SIGMA} S/m,\n"
        f"           reflecting_surface_height: {surface_m} m}}\n"
    )


def _scenario(
    tmp_path: Path,
    motion: Motion,
    *,
    surface_m: float = 0.0,
    polarisation: str = "linear_z",
    gcs_pattern: str = "{parametric: isotropic}",
    primary: str = "{model: itu_p525}",
    seconds: int = 10,
    extra: str | None = None,
) -> Path:
    write_gtx(tmp_path / "geoid.gtx", -31.0, 139.0, 0.5, 5, 5, lambda la, lo: la * 0.0 + N_M)
    return write_link_scenario(
        tmp_path,
        motion,
        sample_times_ns(0, 100_000_000, 10 * seconds + 1),
        scenario_keys="  gap_limit: 0.5 s\n  analysis_step: 1 s\n",
        environment="environment:\n  geoid_grids: {EGM96: geoid.gtx}\n",
        gcs_pattern=gcs_pattern,
        gcs_polarisation=polarisation,
        uav_polarisation=polarisation,
        primary=primary,
        link_extra=_two_ray(surface_m) if extra is None else extra,
    )


def col(out: object, name: str) -> np.ndarray:
    return np.asarray(out.table.column(name).values)  # type: ignore[attr-defined]


GCS_ECEF = geodetic_to_ecef(math.radians(GCS[0]), math.radians(GCS[1]), GCS[2])
# An aircraft 2 km north of the station at 300 m, flying north at 60 m/s.
AIRCRAFT = straight_line(GCS[0] + 2000.0 / 110_850.0, GCS[1], 300.0, (60.0, 0.0, 0.0))


def _expected(rx_ecef: np.ndarray, surface_m: float) -> tuple[float, float, float, float]:
    """(A_2ray dB, free-space loss dB, psi rad, d_1 m) for isotropic antennas, by hand."""
    lat1, lon1, h_tx = ecef_to_geodetic(GCS_ECEF)
    lat2, lon2, h_rx = ecef_to_geodetic(rx_ecef)
    h1 = float(h_tx) - (surface_m + N_M)
    h2 = float(h_rx) - (surface_m + N_M)
    d = float(geodesic_inverse(lat1, lon1, lat2, lon2).distance_m)
    r0 = math.sqrt(d * d + (h2 - h1) ** 2)
    r12 = math.sqrt(d * d + (h1 + h2) ** 2)
    dr = 4.0 * h1 * h2 / (r0 + r12)
    psi = math.atan2(h1 + h2, d)
    r_g, phi_g = reflection_coefficient(np.array(psi), F_HZ, EPS, SIGMA, "vertical")
    lam = SPEED_OF_LIGHT_M_PER_S / F_HZ
    total = 1.0 + (r0 / r12) * float(r_g) * np.exp(1j * (float(phi_g) + 2 * math.pi * dr / lam))
    rng = float(np.linalg.norm(rx_ecef - GCS_ECEF))
    fsl = 20.0 * math.log10(4.0 * math.pi * rng / lam)  # ITU-R P.525 eq. (4) in metres
    return -20.0 * math.log10(abs(total)), fsl, psi, d * h1 / (h1 + h2)


@pytest.mark.construct
@pytest.mark.req("CONV-10.4-05")
def test_two_ray_term_in_a_run_matches_the_closed_form(tmp_path: Path) -> None:
    out = compute_run(load_scenario(_scenario(tmp_path, AIRCRAFT)), strict=True)
    ok = np.isfinite(col(out, "rx_power_min_dbm"))
    assert np.count_nonzero(ok) >= 9
    for label in ("min", "max"):
        t = col(out, f"time_at_{label}_s")
        a = col(out, f"ground_reflection_loss_at_{label}_db")
        for k in np.flatnonzero(ok):
            expected, fsl, _, _ = _expected(AIRCRAFT.position(np.array([t[k]]))[0], 0.0)
            # 1e-6 dB: the aircraft's position passes through the CSV log and linear
            # resampling (sub-micrometre on a straight line); at 1.35 GHz a micrometre of
            # path difference moves the phase by 3e-5 rad, a few 1e-6 dB away from a null.
            assert a[k] == pytest.approx(expected, abs=1e-6)
            # The row's terms add up: basic loss = free space + two-ray (decision 0021).
            basic = col(out, f"basic_loss_at_{label}_db")[k]
            free = col(out, f"free_space_loss_at_{label}_db")[k]
            assert basic == pytest.approx(free + a[k], abs=1e-9)
            assert free == pytest.approx(fsl, abs=1e-6)
    # The term is signed: over this flight both additions (negative) and cancellations occur.
    assert np.nanmin(col(out, "ground_reflection_loss_at_max_db")) < 0.0
    assert np.nanmax(col(out, "ground_reflection_loss_at_min_db")) > 3.0


@pytest.mark.construct
@pytest.mark.req("CONV-10.4-12")
def test_the_gain_toward_the_reflection_point_comes_from_the_pattern(tmp_path: Path) -> None:
    # A vertical half-wave dipole on the station (antenna z axis = body z = down, so the
    # dipole axis is vertical). Its gain at angle theta from the axis is, in closed form,
    # G = 1.6409 [cos(pi/2 cos theta) / sin theta]^2 (2.15 dBi broadside; design doc 5).
    # The direct ray climbs to the aircraft and the reflected ray descends to the sea, so
    # their angles from the axis differ, and so do the gains.
    path = _scenario(tmp_path, AIRCRAFT, gcs_pattern="{parametric: half_wave_dipole}")
    out = compute_run(load_scenario(path), strict=True)
    ok = np.isfinite(col(out, "rx_power_min_dbm"))
    t = col(out, "time_at_min_s")
    lat1, lon1, _ = ecef_to_geodetic(GCS_ECEF)
    for k in np.flatnonzero(ok):
        rx = AIRCRAFT.position(np.array([t[k]]))[0]
        _, _, _, d1 = _expected(rx, 0.0)
        lat2, lon2, _ = ecef_to_geodetic(rx)
        azimuth = geodesic_inverse(lat1, lon1, lat2, lon2).azimuth1_rad
        s_lat, s_lon, _ = geodesic_direct(lat1, lon1, azimuth, d1)
        spec = geodetic_to_ecef(s_lat, s_lon, 0.0 + N_M)
        down = ecef_vector_to_ned(spec - GCS_ECEF, lat1, lon1)
        theta = math.acos(float(down[2]) / float(np.linalg.norm(down)))
        assert theta < math.pi / 2  # the reflected ray leaves below the horizontal
        g = 1.6409 * (math.cos(math.pi / 2 * math.cos(theta)) / math.sin(theta)) ** 2
        # 0.01 dB: the Stage 5 tolerance between the parametric dipole and its formula.
        assert col(out, "tx_reflection_gain_at_min_dbi")[k] == pytest.approx(
            10.0 * math.log10(g), abs=0.01
        )
        assert (
            abs(col(out, "tx_reflection_gain_at_min_dbi")[k] - col(out, "tx_gain_at_min_dbi")[k])
            > 0.01
        )
    # The isotropic aircraft antenna has 0 dBi along both rays.
    assert np.allclose(col(out, "rx_reflection_gain_at_min_dbi")[ok], 0.0, atol=1e-12)


@pytest.mark.construct
@pytest.mark.req("CONV-11.2-06")
def test_fast_nulls_between_step_centres_show_in_the_worst_aggregate(tmp_path: Path) -> None:
    # The path difference 2 h1 h2 / d changes by about 1.6 m/s here, some seven wavelengths
    # a second at 1.35 GHz, so each 1 s step holds several nulls. The worst received power
    # of a step must be the lowest of its ten fast samples, computed by hand, and well
    # below the sample at the step centre.
    out = compute_run(load_scenario(_scenario(tmp_path, AIRCRAFT)), strict=True)
    ok = np.isfinite(col(out, "rx_power_min_dbm"))
    times = col(out, "time_s")
    deeper = 0
    for k in np.flatnonzero(ok):
        window = np.arange(times[k] - 0.5, times[k] + 0.5 - 1e-9, 0.1)
        powers = []
        for t in window:
            a, fsl, _, _ = _expected(AIRCRAFT.position(np.array([t]))[0], 0.0)
            # 10 W = 40 dBm, 2 dB tx feeder, 1.5 dB rx feeder, isotropic, linear_z on level
            # platforms: no polarisation loss (write_link_scenario's radios).
            powers.append(40.0 - 2.0 - (fsl + a) - 1.5)
        assert col(out, "rx_power_min_dbm")[k] == pytest.approx(min(powers), abs=1e-6)
        centre = powers[5]
        deeper += min(powers) < centre - 3.0
    # From the hand-computed powers above, 4 of the 9 full steps have a fast sample more
    # than 3 dB below the centre sample; a step-centre evaluation would hide those nulls.
    assert deeper >= 3


@pytest.mark.construct
@pytest.mark.req("CONV-10.4-12")
def test_curvature_check_flags_long_paths_only(tmp_path: Path) -> None:
    # Station 10 m above a surface at 185 m above sea level (205 m above the ellipsoid).
    # Near: a vehicle 1 km away, 20 m above the surface: the Earth drops 500^2/(2 a_e) =
    # 0.015 m below the reflection point, moving the phase by ~0.02 rad < pi/8: no flag.
    # Far: 30 km away the drop is metres and the phase moves by radians: flagged.
    near = straight_line(GCS[0] + 1000.0 / 110_850.0, GCS[1], 225.0, (5.0, 0.0, 0.0))
    far = straight_line(GCS[0] + 30_000.0 / 110_850.0, GCS[1], 300.0, (5.0, 0.0, 0.0))
    (tmp_path / "near").mkdir()
    (tmp_path / "far").mkdir()
    out_near = compute_run(load_scenario(_scenario(tmp_path / "near", near, surface_m=185.0)))
    out_far = compute_run(load_scenario(_scenario(tmp_path / "far", far, surface_m=185.0)))
    # The first and last steps hang half outside the log's span and are null by design
    # (no extrapolation); the rows between are computed.
    inner = slice(1, -1)
    near_flags = out_near.table.column("flags").values[inner]
    far_flags = out_far.table.column("flags").values[inner]
    assert not any("two_ray_flat_earth" in f for f in near_flags)
    assert all("two_ray_flat_earth" in f for f in far_flags)
    assert "two_ray_flat_earth" in out_far.manifest["flags"]  # type: ignore[operator]
    # Flagged rows are still computed (design doc 10.2).
    assert np.all(np.isfinite(col(out_far, "rx_power_min_dbm")[inner]))
    assert np.all(np.isfinite(col(out_near, "rx_power_min_dbm")[inner]))


@pytest.mark.unit
@pytest.mark.req("CONV-13.1-03")
@pytest.mark.parametrize(
    ("kwargs", "flag"),
    [
        ({"polarisation": "rhcp"}, "two_ray_polarisation_unsupported"),
        ({"surface_m": 400.0}, "two_ray_below_surface"),
    ],
)
def test_cases_two_ray_cannot_compute_are_null(
    tmp_path: Path, kwargs: dict[str, object], flag: str
) -> None:
    out = compute_run(load_scenario(_scenario(tmp_path, AIRCRAFT, **kwargs)))  # type: ignore[arg-type]
    assert np.all(np.isnan(col(out, "rx_power_min_dbm")))
    assert all(flag in f for f in out.table.column("flags").values)


@pytest.mark.unit
@pytest.mark.req("CONV-10.3-03")
@pytest.mark.parametrize(
    ("primary", "extra", "message"),
    [
        (
            "{model: itu_p528, polarisation: vertical, msl_datum: EGM96}",
            None,
            "cannot be combined with primary 'itu_p528'",
        ),
        (
            "{model: itu_p525}",
            "      additional:\n"
            "        - {model: two_ray, polarisation: vertical, msl_datum: EGM96,\n"
            "           ground_permittivity: 80, ground_conductivity: 5 S/m}\n",
            "reflecting_surface_height",
        ),
        (
            "{model: two_ray, polarisation: vertical, msl_datum: EGM96, ground_permittivity: 80,"
            " ground_conductivity: 5 S/m, reflecting_surface_height: 0 m}",
            "",
            "two_ray",
        ),
    ],
)
def test_two_ray_selections_are_checked_at_load(
    tmp_path: Path, primary: str, extra: str | None, message: str
) -> None:
    with pytest.raises(ScenarioError, match=message):
        load_scenario(_scenario(tmp_path, AIRCRAFT, primary=primary, extra=extra))
