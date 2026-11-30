"""Parsing of quantity strings at the boundary (design doc section 3.1).

A quantity string is a number followed by a unit symbol, for example
``"1.35 GHz"`` or ``"-30.0 deg"``. Parsing returns a float64 in the internal
unit of the quantity's dimension:

============  =============  =========================================
Dimension     Internal unit  Accepted unit symbols
============  =============  =========================================
length        metre          ``m``, ``km``, ``ft``, ``NM``
duration      second         ``s``, ``ms``, ``min``, ``h``
frequency     hertz          ``Hz``, ``kHz``, ``MHz``, ``GHz``
angle         radian         ``deg``, ``degree``, ``rad``
power level   dBm            ``dBm``, ``dBW``, ``W``, ``mW``
power         watt           ``W``, ``mW``, ``dBm``, ``dBW``
gain          dBi            ``dBi``
loss, ratio   dB             ``dB``
temperature   kelvin         ``K``
conductivity  S/m            ``S/m``, ``mS/m``
============  =============  =========================================

Rules (decision 0006):

- Unit symbols are case-sensitive (``mW`` is not ``MW``; ``MHz`` is not ``mHz``).
- White space between the number and the unit is optional.
- A bare number, an unknown unit, a unit of the wrong dimension, or a value
  that is not finite is a :class:`UnitError`. Nothing is assumed.
- Conversion factors are exact definitions: 1 ft = 0.3048 m (international
  foot, 1959 agreement); 1 NM = 1852 m (international nautical mile, BIPM SI
  Brochure, 8th edition, Table 8); 1 deg = pi/180 rad; dBm = 10 log10(P / 1 mW).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum


class UnitError(ValueError):
    """A quantity string cannot be parsed; the message says why and what is accepted."""


class Dimension(Enum):
    """Physical dimension of a quantity, which fixes its internal unit."""

    LENGTH = "length"
    DURATION = "duration"
    FREQUENCY = "frequency"
    ANGLE = "angle"
    POWER_LEVEL = "power level"
    POWER = "power"
    GAIN = "gain"
    LOSS = "loss"
    TEMPERATURE = "temperature"
    CONDUCTIVITY = "conductivity"


@dataclass(frozen=True)
class _Unit:
    internal: str
    convert: Callable[[Decimal], float]


def _scale(factor: str) -> Callable[[Decimal], float]:
    # The product is formed exactly in decimal and rounded to float64 once,
    # so "1.1 km" gives the float64 nearest to 1100 m.
    exact = Decimal(factor)
    return lambda value: float(value * exact)


def _identity(value: Decimal) -> float:
    return float(value)


def _float_fn(fn: Callable[[float], float]) -> Callable[[Decimal], float]:
    return lambda value: fn(float(value))


def _w_to_dbm(value_w: float) -> float:
    if not value_w > 0.0:
        raise UnitError(f"a power must be greater than zero to express it in dBm, got {value_w} W")
    return 10.0 * math.log10(value_w / 1e-3)


def _dbm_to_w(value_dbm: float) -> float:
    return 1e-3 * math.pow(10.0, value_dbm / 10.0)


# dBW to dBm: 10 log10(1 W / 1 mW) = 30 dB exactly.
_DBW_TO_DBM = Decimal(30)

_UNITS: dict[Dimension, dict[str, _Unit]] = {
    Dimension.LENGTH: {
        "m": _Unit("m", _identity),
        "km": _Unit("m", _scale("1000")),
        "ft": _Unit("m", _scale("0.3048")),
        "NM": _Unit("m", _scale("1852")),
    },
    Dimension.DURATION: {
        "s": _Unit("s", _identity),
        "ms": _Unit("s", _scale("0.001")),
        "min": _Unit("s", _scale("60")),
        "h": _Unit("s", _scale("3600")),
    },
    Dimension.FREQUENCY: {
        "Hz": _Unit("Hz", _identity),
        "kHz": _Unit("Hz", _scale("1e3")),
        "MHz": _Unit("Hz", _scale("1e6")),
        "GHz": _Unit("Hz", _scale("1e9")),
    },
    Dimension.ANGLE: {
        "rad": _Unit("rad", _identity),
        "deg": _Unit("rad", _float_fn(math.radians)),
        "degree": _Unit("rad", _float_fn(math.radians)),
    },
    Dimension.POWER_LEVEL: {
        "dBm": _Unit("dBm", _identity),
        "dBW": _Unit("dBm", lambda value: float(value + _DBW_TO_DBM)),
        "W": _Unit("dBm", _float_fn(_w_to_dbm)),
        "mW": _Unit("dBm", lambda value: _w_to_dbm(float(value * Decimal("0.001")))),
    },
    Dimension.POWER: {
        "W": _Unit("W", _identity),
        "mW": _Unit("W", _scale("0.001")),
        "dBm": _Unit("W", _float_fn(_dbm_to_w)),
        "dBW": _Unit("W", lambda value: _dbm_to_w(float(value + _DBW_TO_DBM))),
    },
    Dimension.GAIN: {"dBi": _Unit("dBi", _identity)},
    Dimension.LOSS: {"dB": _Unit("dB", _identity)},
    Dimension.TEMPERATURE: {"K": _Unit("K", _identity)},
    # Ground conductivity for ITU-R P.526 (decision 0019): siemens per metre.
    Dimension.CONDUCTIVITY: {"S/m": _Unit("S/m", _identity), "mS/m": _Unit("S/m", _scale("0.001"))},
}

# Number: optional sign, digits with optional fraction (or a leading-dot
# fraction), optional exponent. "nan", "inf" and hexadecimal are not numbers here.
_QUANTITY = re.compile(
    r"^\s*(?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(?P<unit>\S.*?)?\s*$"
)


def accepted_units(dimension: Dimension) -> tuple[str, ...]:
    """Return the unit symbols accepted for a dimension, in documentation order."""
    return tuple(_UNITS[dimension])


def internal_unit(dimension: Dimension) -> str:
    """Return the internal unit of a dimension (for example ``"m"`` or ``"dBm"``)."""
    return next(iter(_UNITS[dimension].values())).internal


def _describe(dimension: Dimension) -> str:
    return f"{dimension.value} units: {', '.join(accepted_units(dimension))}"


def _unknown_unit(symbol: str, dimension: Dimension, where: str) -> str:
    """Message for an unknown unit, with a hint if it belongs to another dimension."""
    hint = ""
    for other, units in _UNITS.items():
        if other is not dimension and symbol in units:
            hint = f"; {symbol!r} is a {other.value} unit"
            break
    else:
        close = [s for s in _UNITS[dimension] if s.casefold() == symbol.casefold()]
        if close:
            hint = f"; unit symbols are case-sensitive, did you mean {close[0]!r}?"
    return f"unknown {dimension.value} unit {symbol!r}{where}{hint} ({_describe(dimension)})"


def parse_quantity(text: object, dimension: Dimension) -> float:
    """Parse a quantity string and return its value in the dimension's internal unit.

    ``text`` is the raw value from a config file. Anything other than a string
    holding a finite number and an accepted unit raises :class:`UnitError`.

    Examples: ``parse_quantity("1.35 GHz", Dimension.FREQUENCY)`` is
    ``1.35e9`` (Hz); ``parse_quantity("10 W", Dimension.POWER_LEVEL)`` is
    ``40.0`` (dBm).
    """
    if not isinstance(text, str):
        if isinstance(text, int | float) and not isinstance(text, bool):
            raise UnitError(
                f"a unit is required: got the bare number {text!r}; "
                f"write it with a unit, for example '{text} {accepted_units(dimension)[0]}' "
                f"({_describe(dimension)})"
            )
        raise UnitError(f"expected a quantity string with a unit, got {type(text).__name__}")
    match = _QUANTITY.match(text)
    if match is None:
        raise UnitError(f"not a quantity: {text!r} (expected a number and a unit, e.g. '1.35 GHz')")
    symbol = match["unit"]
    if symbol is None:
        raise UnitError(f"a unit is required: {text!r} has no unit ({_describe(dimension)})")
    unit = _UNITS[dimension].get(symbol)
    if unit is None:
        raise UnitError(_unknown_unit(symbol, dimension, f" in {text!r}"))
    number = Decimal(match["number"])
    if not math.isfinite(float(number)):
        raise UnitError(f"value is not finite: {text!r}")
    value = unit.convert(number)
    if not math.isfinite(value):
        raise UnitError(f"value is not finite after conversion to {unit.internal}: {text!r}")
    return value


_ARRAY_DIMENSIONS = (Dimension.LENGTH, Dimension.DURATION, Dimension.FREQUENCY, Dimension.ANGLE)


def column_scale(symbol: str, dimension: Dimension) -> float:
    """Factor that converts values in unit ``symbol`` to the internal unit.

    For the dimensions whose units differ only by a factor (length, duration,
    frequency, angle), so that a log column can be converted as a whole
    array: ``internal = values * column_scale("ft", Dimension.LENGTH)``.
    Raises :class:`UnitError` for an unknown symbol or another dimension.
    """
    if dimension not in _ARRAY_DIMENSIONS:
        raise UnitError(f"{dimension.value} columns cannot be converted by a scale factor")
    unit = _UNITS[dimension].get(symbol)
    if unit is None:
        raise UnitError(_unknown_unit(symbol, dimension, ""))
    return unit.convert(Decimal(1))
