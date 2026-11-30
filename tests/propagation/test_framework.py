"""The propagation plugin framework (Stage 7; design doc section 10).

Envelope checks per dimension, strict mode, the composition rules, and the
two models' declarations. P.528's envelope comes from P.528-5 Annex 2
section 1; the NTIA code's own limits from include/p528.h and its README.
"""

from __future__ import annotations

import math
from typing import Literal

import pytest

from link_lyrebird.propagation import (
    Dimension,
    Envelope,
    ModelResult,
    OutOfEnvelopeError,
    Parameters,
    PathInputs,
    Range,
    check_envelope,
    free_space_loss_db,
    get_model,
    registered,
)
from link_lyrebird.propagation.registry import PlannedModel, selection_issues


def path(**changes: object) -> PathInputs:
    base: dict[str, object] = {
        "frequency_hz": 1.2e9,
        "range_m": 50_000.0,
        "distance_m": 50_000.0,
        "heights_m": (15.0, 3000.0),
        "time_percent": 50.0,
        "polarisation": "horizontal",
    }
    base.update(changes)
    return PathInputs(**base)  # type: ignore[arg-type]


@pytest.mark.unit
@pytest.mark.req("CONV-10.2-02")
@pytest.mark.req("CONV-10.4-07")
@pytest.mark.parametrize(
    ("change", "dimension"),
    [
        ({"frequency_hz": 99e6}, Dimension.FREQUENCY),
        ({"frequency_hz": 30.1e9}, Dimension.FREQUENCY),
        ({"heights_m": (1.4, 3000.0)}, Dimension.HEIGHT),
        ({"heights_m": (15.0, 20_001.0)}, Dimension.HEIGHT),
        ({"time_percent": 0.5}, Dimension.TIME_PERCENT),
        ({"time_percent": 99.5}, Dimension.TIME_PERCENT),
    ],
)
def test_each_envelope_dimension_flags_and_strict_mode_refuses(
    change: dict[str, object], dimension: Dimension
) -> None:
    """PLAN.md Stage 7: a call outside each envelope dimension sets the flag naming
    that dimension; in strict mode it raises. Limits: P.528-5 Annex 2 section 1."""
    p528 = get_model("itu_p528")
    assert check_envelope(p528, path(), strict=True) == frozenset()
    assert check_envelope(p528, path(**change), strict=False) == {dimension.flag}
    with pytest.raises(OutOfEnvelopeError, match=dimension.value):
        check_envelope(p528, path(**change), strict=True)
    # The limits are inclusive.
    edge = path(frequency_hz=100e6, heights_m=(1.5, 20_000.0), time_percent=1.0)
    assert check_envelope(p528, edge, strict=True) == frozenset()


@pytest.mark.unit
@pytest.mark.req("CONV-10.2-01")
@pytest.mark.req("CONV-10.2-02")
def test_p528_outside_its_envelope_is_computed_where_the_code_allows_else_nan() -> None:
    p528 = get_model("itu_p528")
    inside = p528.evaluate(path())
    assert math.isfinite(inside.loss_db) and inside.flags == frozenset()
    assert inside.mode in ("line_of_sight", "diffraction", "troposcatter")
    assert set(inside.components_db) == {"model_free_space_loss_db", "atmospheric_absorption_db"}
    # 25 km: above the Recommendation's 20 km, inside the NTIA code's 80 km: computed, flagged.
    high = p528.evaluate(path(heights_m=(15.0, 25_000.0)))
    assert math.isfinite(high.loss_db) and "p528_warning_height_limit" in high.flags
    # Below 1.5 m and at 50 MHz the code refuses: NaN, never a clamped value.
    for bad in (path(heights_m=(1.0, 3000.0)), path(frequency_hz=50e6), path(time_percent=0.5)):
        result = p528.evaluate(bad)
        assert math.isnan(result.loss_db) and "p528_not_computed" in result.flags
    # The low/high order does not matter: the model sorts the heights.
    swapped = p528.evaluate(path(heights_m=(3000.0, 15.0)))
    assert swapped.loss_db == inside.loss_db


@pytest.mark.unit
@pytest.mark.req("CONV-10-01")
@pytest.mark.req("CONV-10.4-01")
@pytest.mark.req("CONV-10.4-02")
@pytest.mark.req("CONV-10.4-09")
def test_models_declare_standard_envelope_and_needs() -> None:
    p525, p528 = get_model("itu_p525"), get_model("itu_p528")
    assert p525.standard.startswith("ITU-R P.525-5") and "equation (5)" in p525.standard
    assert p525.kind == "primary" and not p525.slow and not p525.needs_profile
    assert p525.envelope.frequency_hz is None  # P.525-5 states no limits
    result = p525.evaluate(path())
    assert result.loss_db == float(free_space_loss_db(50_000.0, 1.2e9))
    assert p528.standard == "ITU-R P.528-5 (09/2021), Annex 2"
    assert "v5.1" in p528.implementation and "sha256" in p528.implementation
    assert p528.kind == "primary" and p528.slow and p528.handles_curvature
    assert not p528.needs_profile and p528.height_reference == "msl"
    assert p528.envelope.frequency_hz == Range(100e6, 30e9)
    assert p528.parameters.required == {"polarisation", "msl_datum"}
    # P.526 (Stage 8, decision 0017): additive, with P.528 only, needs a raw profile, and
    # declares the 30 MHz lower bound from P.526-16 section 4.
    p526 = get_model("itu_p526_obstacles")
    assert not isinstance(p526, PlannedModel)
    assert p526.standard.startswith("ITU-R P.526-16")
    assert p526.kind == "additive" and p526.slow and p526.needs_profile
    assert p526.handles_curvature and p526.height_reference == "msl"
    assert p526.allowed_primaries == {"itu_p528"}
    assert p526.envelope.frequency_hz == Range(30e6, math.inf)
    assert p526.parameters.required == {
        "polarisation",
        "msl_datum",
        "ground_permittivity",
        "ground_conductivity",
    }


class _Additive:
    """A stand-in additive model, for the composition rules only."""

    id = "test_additive"
    standard = "test"
    implementation = "test"
    envelope = Envelope(source="test")
    needs_profile = False
    handles_curvature = False
    kind: Literal["primary", "additive"] = "additive"
    parameters = Parameters(optional=frozenset({"time_percent"}))
    height_reference: Literal["ellipsoidal", "msl"] = "ellipsoidal"
    allowed_primaries = frozenset({"itu_p528"})
    slow = True

    def evaluate(self, inputs: PathInputs) -> ModelResult:
        return ModelResult(1.0)


@pytest.mark.unit
@pytest.mark.req("CONV-10.3-02")
@pytest.mark.req("CONV-10.3-03")
def test_composition_rules() -> None:
    """PLAN.md Stage 7: a disallowed primary and additive combination is a load error."""
    p528_keys = frozenset({"polarisation", "msl_datum"})
    with registered(_Additive()):
        assert selection_issues(("itu_p528", p528_keys), [("test_additive", frozenset())]) == []
        issues = selection_issues(("itu_p525", frozenset()), [("test_additive", frozenset())])
        assert issues == [
            (
                0,
                "'test_additive' cannot be combined with primary 'itu_p525' "
                "(allowed primaries: itu_p528); it would count a loss twice",
            )
        ]
        assert (
            "is a additive model, not primary"
            in selection_issues(("test_additive", frozenset()), [])[0][1]
        )
        assert (
            "is a primary model, not additive"
            in selection_issues(("itu_p528", p528_keys), [("itu_p525", frozenset())])[0][1]
        )
        bad = selection_issues(("itu_p528", frozenset({"msl_datum"})), [])
        assert bad == [(None, "'itu_p528' needs polarisation (no default)")]
        extra = selection_issues(("itu_p525", frozenset({"polarisation"})), [])
        assert extra == [(None, "'itu_p525' does not take polarisation")]
    with pytest.raises(KeyError):
        get_model("test_additive")  # unregistered again
