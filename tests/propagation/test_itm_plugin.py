"""The ITM plugin's envelope, flags and adapter (PLAN.md Stage 9; decision 0021).

Limits come from the NTIA ITM v1.4 README ("Common Inputs" table: 0.5 <= h <=
3000 m, 20 <= f <= 20000 MHz; first paragraph: "distance (greater than 1
km)") and from src/ValidateInputs.cpp, which warns for h < 1 m or > 1000 m and
f < 40 MHz or > 10 000 MHz before refusing outside the README limits.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from link_lyrebird.geometry.profile import Profile
from link_lyrebird.propagation.itm import DEFAULTS, Itm, mdvar, pfl_from_profile
from link_lyrebird.propagation.model import OutOfEnvelopeError, PathInputs, check_envelope

ITM = Itm()


def _flat_profile(length_m: float = 10_000.0, n: int = 101, msl_m: float = 100.0) -> Profile:
    d = np.linspace(0.0, length_m, n)
    h = np.full(n, msl_m)
    z = np.zeros(n)
    return Profile(d, z, z, h, h, np.zeros(n, dtype=bool), z, "test")


def _path(
    *,
    f_hz: float = 1e9,
    heights: tuple[float, float] = (10.0, 10.0),
    distance_m: float = 10_000.0,
    profile: Profile | None = None,
) -> PathInputs:
    # The defaults of decision 0021, written out (the pipeline resolves them).
    return PathInputs(
        frequency_hz=f_hz,
        range_m=math.nan,
        distance_m=distance_m,
        heights_m=heights,
        time_percent=50.0,
        polarisation="horizontal",
        ground_permittivity=15.0,
        ground_conductivity_s_per_m=0.005,
        profile=_flat_profile(distance_m) if profile is None else profile,
        location_percent=50.0,
        situation_percent=50.0,
        climate="continental_temperate",
        surface_refractivity_n_units=301.0,
        variability_mode="broadcast",
        eliminate_location_variability=True,
        eliminate_situation_variability=False,
    )


@pytest.mark.unit
@pytest.mark.req("CONV-10.2-02")
@pytest.mark.req("CONV-10.2-03")
@pytest.mark.req("CONV-10.4-03")
@pytest.mark.parametrize(
    ("kwargs", "flag"),
    [
        ({"f_hz": 19.99e6}, "out_of_envelope_frequency"),
        ({"f_hz": 20_000.01e6}, "out_of_envelope_frequency"),
        ({"heights": (0.49, 10.0)}, "out_of_envelope_height"),
        ({"heights": (10.0, 3000.01)}, "out_of_envelope_height"),
        ({"distance_m": 999.0}, "out_of_envelope_distance"),
    ],
)
def test_each_envelope_dimension_flags_and_strict_mode_refuses(
    kwargs: dict[str, object], flag: str
) -> None:
    path = _path(**kwargs)  # type: ignore[arg-type]
    assert check_envelope(ITM, path, strict=False) == frozenset({flag})
    with pytest.raises(OutOfEnvelopeError, match="ntia_itm"):
        check_envelope(ITM, path, strict=True)


@pytest.mark.unit
@pytest.mark.parametrize(
    "kwargs",
    [
        {"f_hz": 20e6},
        {"f_hz": 20_000e6},
        {"heights": (0.5, 3000.0)},
        {"distance_m": 1000.0},
    ],
)
def test_the_envelope_limits_themselves_are_inside(kwargs: dict[str, object]) -> None:
    # The README limits are inclusive (0.5 <= h <= 3000, 20 <= f <= 20000).
    assert check_envelope(ITM, _path(**kwargs), strict=False) == frozenset()  # type: ignore[arg-type]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("heights", "error"),
    [
        ((0.4, 10.0), "itm_error_tx_terminal_height"),
        ((10.0, 3100.0), "itm_error_rx_terminal_height"),
    ],
)
def test_outside_what_itm_accepts_is_nan_never_clamped(
    heights: tuple[float, float], error: str
) -> None:
    result = ITM.evaluate(_path(heights=heights))
    assert math.isnan(result.loss_db)
    assert {"itm_not_computed", error} <= result.flags
    assert result.mode is None


@pytest.mark.unit
def test_itm_warnings_become_flags() -> None:
    # ValidateInputs.cpp: h < 1.0 m sets WARN__TX_TERMINAL_HEIGHT (0x0001) but computes;
    # f < 40 MHz sets WARN__FREQUENCY (0x0004).
    result = ITM.evaluate(_path(heights=(0.8, 10.0), f_hz=30e6))
    assert math.isfinite(result.loss_db)
    assert {"itm_warning_tx_terminal_height", "itm_warning_frequency"} <= result.flags
    assert "itm_not_computed" not in result.flags
    clean = ITM.evaluate(_path())
    assert not any(f.startswith("itm_warning_") for f in clean.flags)


@pytest.mark.unit
@pytest.mark.req("CONV-7.1-04")
def test_missing_terrain_or_height_is_null() -> None:
    holed = _flat_profile()
    holed.height_m[40] = np.nan
    result = ITM.evaluate(_path(profile=holed))
    assert math.isnan(result.loss_db) and result.flags == frozenset({"terrain_missing"})
    result = ITM.evaluate(_path(heights=(math.nan, 10.0)))
    assert math.isnan(result.loss_db) and result.flags == frozenset({"terrain_missing"})


@pytest.mark.unit
def test_pfl_format_and_uneven_profiles() -> None:
    # README: pfl[0] = number of elevation points - 1, pfl[1] = resolution in metres.
    d = np.array([0.0, 30.0, 60.0, 90.0])
    assert pfl_from_profile(d, np.array([1.0, 2.0, 3.0, 4.0])) == [3.0, 30.0, 1.0, 2.0, 3.0, 4.0]
    with pytest.raises(ValueError, match="equally spaced"):
        pfl_from_profile(np.array([0.0, 30.0, 61.0, 90.0]), np.zeros(4))


@pytest.mark.unit
def test_profile_heights_are_used_above_sea_level() -> None:
    # The same terrain given as 100 m above the ellipsoid with N = 30 m (70 m above sea
    # level) must give the 70 m result, not the 100 m one: ITM's surface refractivity
    # N_s = N_0 exp(-h_sys / 9460 m) depends on the terrain's height above sea level.
    n = 101
    d = np.linspace(0.0, 10_000.0, n)
    h, z = np.full(n, 100.0), np.zeros(n)
    with_geoid = Profile(d, z, z, h, h, np.zeros(n, dtype=bool), np.full(n, 30.0), "test")
    at_70 = ITM.evaluate(_path(profile=_flat_profile(msl_m=70.0))).loss_db
    at_100 = ITM.evaluate(_path(profile=_flat_profile(msl_m=100.0))).loss_db
    assert at_70 != at_100
    assert ITM.evaluate(_path(profile=with_geoid)).loss_db == at_70


@pytest.mark.unit
def test_mdvar_codes() -> None:
    # README: mode 0 single message, 1 accidental, 2 mobile, 3 broadcast; + 10 if location
    # variability is eliminated, + 20 if direct situation variability is eliminated.
    assert mdvar("single_message", False, False) == 0
    assert mdvar("broadcast", True, False) == 13
    assert mdvar("mobile", False, True) == 22
    assert mdvar("accidental", True, True) == 31


@pytest.mark.unit
def test_swapped_terminals_change_the_answer() -> None:
    # A sign/argument-order check: on an irregular profile, swapping the two heights
    # (or reversing the profile alone) must change the loss.
    n = 101
    d = np.linspace(0.0, 10_000.0, n)
    h = 100.0 + 60.0 * np.exp(-(((d - 2500.0) / 400.0) ** 2))
    z = np.zeros(n)
    prof = Profile(d, z, z, h, h, np.zeros(n, dtype=bool), z, "test")
    a = ITM.evaluate(_path(profile=prof, heights=(5.0, 30.0))).loss_db
    b = ITM.evaluate(_path(profile=prof, heights=(30.0, 5.0))).loss_db
    assert abs(a - b) > 0.1


@pytest.mark.unit
@pytest.mark.req("CONV-10.4-11")
def test_every_default_cites_its_source() -> None:
    # Decision 0021: every ITM key except msl_datum has a default, each with a source.
    assert ITM.parameters.required == frozenset({"msl_datum"})
    assert ITM.parameters.optional == frozenset({"time_percent", *DEFAULTS})
    for key, default in DEFAULTS.items():
        assert "wiki" in default.source or "P.528-5" in default.source, key
    assert DEFAULTS["ground_permittivity"].value == 15.0
    assert DEFAULTS["ground_conductivity"].value == 0.005
    assert DEFAULTS["surface_refractivity"].value == 301.0
