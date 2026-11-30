"""Quantity parsing at the boundary (Stage 1; design doc section 3.1).

Expected values are exact unit definitions, not output of the parser:

- 1 km = 1000 m; 1 ft = 0.3048 m (international foot, 1959 agreement);
  1 NM = 1852 m (BIPM SI Brochure, 8th ed., Table 8).
- 1 kHz = 1e3 Hz, 1 MHz = 1e6 Hz, 1 GHz = 1e9 Hz.
- 1 degree = pi/180 rad.
- P_dBm = P_dBW + 30, because 10 log10(1 W / 1 mW) = 30 dB.
- 1 mW = 1e-3 W.
"""

import math

import pytest
from design_doc import units_table

from link_lyrebird.units import Dimension, UnitError, accepted_units, internal_unit, parse_quantity

# Boundary unit symbol from the design doc table -> (dimension, input, expected internal value).
# Each case uses a value other than 1 so that a wrong factor cannot hide behind 1 x 1.
EXPECTED: dict[str, tuple[Dimension, str, float]] = {
    "m": (Dimension.LENGTH, "2.5 m", 2.5),
    "km": (Dimension.LENGTH, "2.5 km", 2500.0),
    "ft": (Dimension.LENGTH, "2.5 ft", 0.762),  # 2.5 x 0.3048 m = 0.762 m
    "NM": (Dimension.LENGTH, "2.5 NM", 4630.0),  # 2.5 x 1852 m = 4630 m
    "kHz": (Dimension.FREQUENCY, "2.5 kHz", 2500.0),
    "MHz": (Dimension.FREQUENCY, "2.5 MHz", 2.5e6),
    "GHz": (Dimension.FREQUENCY, "1.35 GHz", 1.35e9),
    "degree": (Dimension.ANGLE, "45 degree", math.pi / 4.0),  # 45 x pi/180 = pi/4
    "dBm": (Dimension.POWER_LEVEL, "-90.5 dBm", -90.5),
    "dBW": (Dimension.POWER_LEVEL, "-90.5 dBW", -60.5),  # -90.5 + 30
    "W": (Dimension.POWER, "2.5 W", 2.5),
    "mW": (Dimension.POWER, "2.5 mW", 2.5e-3),
    "dBi": (Dimension.GAIN, "-3.5 dBi", -3.5),
    "dB": (Dimension.LOSS, "1.5 dB", 1.5),
    "K": (Dimension.TEMPERATURE, "290 K", 290.0),
    "S/m": (Dimension.CONDUCTIVITY, "0.005 S/m", 0.005),
    "mS/m": (Dimension.CONDUCTIVITY, "5 mS/m", 0.005),  # 5 x 0.001 S/m
}

# Units the design doc table lists that are not quantity strings.
NOT_QUANTITIES = {"ISO 8601 UTC"}  # timestamps: tested in tests/scenario (epoch_utc)

# Every result is one decimal-to-binary rounding of an exact value (or one
# multiplication by pi/180), so it may differ from the float64 expected value
# by at most one unit in the last place: relative 2.2e-16. 1e-15 allows that.
REL_TOL = 1e-15


def _boundary_units() -> list[str]:
    return sorted({u for row in units_table() for u in row.boundary_units} - NOT_QUANTITIES)


@pytest.mark.unit
@pytest.mark.req("CONV-3-01")
@pytest.mark.req("CONV-3.1-01")
@pytest.mark.parametrize("symbol", _boundary_units())
def test_every_design_doc_unit_parses_to_internal_value(symbol: str) -> None:
    assert symbol in EXPECTED, f"design doc lists unit {symbol!r} with no expected value here"
    dimension, text, expected = EXPECTED[symbol]
    assert math.isclose(parse_quantity(text, dimension), expected, rel_tol=REL_TOL)


@pytest.mark.unit
@pytest.mark.req("CONV-3-02")
def test_internal_units_match_design_doc_table() -> None:
    table = {row.suffix: row.internal_unit for row in units_table()}
    # The design doc spells units out; the code uses symbols.
    spelled = {"metre": "m", "second": "s", "hertz": "Hz", "radian": "rad", "watt": "W",
               "kelvin": "K", "dBm": "dBm", "dBi": "dBi", "dB": "dB",
               "siemens per metre": "S/m"}  # fmt: skip
    expected = {
        "_m": Dimension.LENGTH,
        "_s": Dimension.DURATION,
        "_hz": Dimension.FREQUENCY,
        "_rad": Dimension.ANGLE,
        "_dbm": Dimension.POWER_LEVEL,
        "_w": Dimension.POWER,
        "_dbi": Dimension.GAIN,
        "_db": Dimension.LOSS,
        "_k": Dimension.TEMPERATURE,
        "_s_per_m": Dimension.CONDUCTIVITY,
    }
    assert set(table) == set(expected)
    for suffix, dimension in expected.items():
        assert internal_unit(dimension) == spelled[table[suffix]], suffix


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "dimension", "expected"),
    [
        # Units accepted beyond the design doc's boundary column (decision 0006).
        ("3 s", Dimension.DURATION, 3.0),
        ("250 ms", Dimension.DURATION, 0.25),
        ("2 min", Dimension.DURATION, 120.0),
        ("1.5 h", Dimension.DURATION, 5400.0),
        ("7 Hz", Dimension.FREQUENCY, 7.0),
        ("0.5 rad", Dimension.ANGLE, 0.5),
        ("-30 deg", Dimension.ANGLE, -math.pi / 6.0),
        # Power level from linear power: 10 log10(10 W / 1e-3 W) = 10 log10(1e4) = 40 dBm.
        ("10 W", Dimension.POWER_LEVEL, 40.0),
        # 10 log10(1 mW / 1 mW) = 0 dBm.
        ("1 mW", Dimension.POWER_LEVEL, 0.0),
        # Linear power from levels: 1e-3 W x 10^(30/10) = 1 W; 0 dBW = 30 dBm = 1 W.
        ("30 dBm", Dimension.POWER, 1.0),
        ("0 dBW", Dimension.POWER, 1.0),
    ],
)
def test_other_accepted_units(text: str, dimension: Dimension, expected: float) -> None:
    # Logarithmic conversions add one more rounding than the scale factors.
    assert math.isclose(parse_quantity(text, dimension), expected, rel_tol=1e-14, abs_tol=1e-14)


@pytest.mark.unit
def test_scale_factors_are_applied_exactly() -> None:
    # 1.1 km: 1.1 has no exact binary form, and 1.1 x 1000.0 in float64 could round
    # differently from the decimal product. The parser multiplies in decimal, so
    # the result is the float64 nearest to exactly 1100 m.
    assert parse_quantity("1.1 km", Dimension.LENGTH) == 1100.0
    assert parse_quantity("0.1 ms", Dimension.DURATION) == 1e-4
    assert parse_quantity("123.456789 MHz", Dimension.FREQUENCY) == 123456789.0


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-01")
@pytest.mark.parametrize("dimension", list(Dimension))
@pytest.mark.parametrize("value", [1.35, 25, 0, -3])
def test_bare_number_is_rejected(dimension: Dimension, value: float) -> None:
    with pytest.raises(UnitError, match="a unit is required"):
        parse_quantity(value, dimension)


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-01")
@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("1.35", "a unit is required"),
        ("  42  ", "a unit is required"),
        (True, "expected a quantity string"),
        (None, "expected a quantity string"),
        (["1 GHz"], "expected a quantity string"),
        ("GHz", "not a quantity"),
        ("", "not a quantity"),
        ("1,35 GHz", "unknown frequency unit ',35 GHz'"),
        ("1.35 Ghz", "case-sensitive, did you mean 'GHz'"),
        ("1.35 mhz", "case-sensitive, did you mean 'MHz'"),
        ("1.35 m", "'m' is a length unit"),
        ("1.35 GHz GHz", "unknown frequency unit"),
        ("nan GHz", "not a quantity"),
        ("inf GHz", "not a quantity"),
        ("0x10 GHz", "unknown frequency unit"),
        ("1e400 GHz", "not finite"),
    ],
)
def test_malformed_quantity_is_rejected(value: object, message: str) -> None:
    with pytest.raises(UnitError, match=message):
        parse_quantity(value, Dimension.FREQUENCY)


@pytest.mark.unit
@pytest.mark.parametrize("text", ["1 MW", "1 mw", "1 w"])
def test_power_units_are_case_sensitive(text: str) -> None:
    # "MW" (megawatt) and "mW" (milliwatt) differ by 1e9; neither is guessed.
    with pytest.raises(UnitError):
        parse_quantity(text, Dimension.POWER_LEVEL)


@pytest.mark.unit
@pytest.mark.parametrize("text", ["0 W", "-1 W", "0 mW"])
def test_non_positive_linear_power_has_no_level(text: str) -> None:
    with pytest.raises(UnitError, match="greater than zero"):
        parse_quantity(text, Dimension.POWER_LEVEL)


@pytest.mark.unit
@pytest.mark.parametrize(
    "text", ["1.35GHz", "  1.35   GHz  ", "+1.35 GHz", "1.35e0 GHz", ".135e1 GHz"]
)
def test_number_formats(text: str) -> None:
    assert parse_quantity(text, Dimension.FREQUENCY) == 1.35e9


@pytest.mark.unit
def test_accepted_units_lists_each_dimension() -> None:
    assert accepted_units(Dimension.LENGTH) == ("m", "km", "ft", "NM")
    for dimension in Dimension:
        assert accepted_units(dimension), dimension
