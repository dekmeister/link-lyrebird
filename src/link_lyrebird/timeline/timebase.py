"""Time bases and the internal timeline (design doc section 3.2).

Instants are held exactly as integer nanoseconds on the GPS time scale,
counted from the GPS epoch (1980-01-06T00:00:00). GPS time is continuous
(no leap seconds), so the difference of two such counts is the elapsed time.
The internal timeline is seconds from the scenario epoch:

    t_s = (gps_ns - epoch_gps_ns) / 1e9

formed from the exact integer difference, so it carries no rounding from the
size of the absolute times.

A log declares its time base:

- ``UTC``: timestamps are UTC. ISO 8601 labels may end in ``Z`` or
  ``+00:00`` or carry no zone; ``23:59:60`` is accepted only at the end of a
  day on which a leap second was inserted. Numeric seconds are Unix time
  (POSIX seconds since 1970-01-01, which do not count leap seconds).
- ``GPS``: timestamps are GPS time. ISO 8601 labels are GPS calendar labels
  (no zone allowed: ``Z`` means UTC); numeric seconds count from the GPS
  epoch; GPS week and seconds of week are also accepted.
- ``boot``: seconds since the logger booted, plus a declared UTC instant of
  boot.

A declared clock offset is added to every timestamp: true time = log time +
clock offset.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from enum import Enum

import numpy as np
import numpy.typing as npt

from link_lyrebird.timeline.leapseconds import BUILT_IN, LeapSecondTable

IntArray = npt.NDArray[np.int64]
FloatArray = npt.NDArray[np.float64]

NS_PER_S = 1_000_000_000
SECONDS_PER_DAY = 86_400
SECONDS_PER_WEEK = 604_800
GPS_EPOCH = date(1980, 1, 6)
_GPS_EPOCH_ORDINAL = GPS_EPOCH.toordinal()
_UNIX_EPOCH_ORDINAL = date(1970, 1, 1).toordinal()

_ISO = re.compile(
    r"^\s*(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})[T ](?P<h>\d{2}):(?P<mi>\d{2}):(?P<s>\d{2})"
    r"(?:\.(?P<f>\d{1,9}))?(?P<zone>Z|\+00:00)?\s*$"
)
_NUMBER = re.compile(r"^\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\s*$")


class TimeBase(Enum):
    UTC = "UTC"
    GPS = "GPS"
    BOOT = "boot"


class TimeFormat(Enum):
    ISO8601 = "iso8601"
    SECONDS = "seconds"
    GPS_WEEK_SECONDS = "gps_week_seconds"


class TimestampError(ValueError):
    """A timestamp cannot be read in its declared time base and format."""


def decimal_seconds_to_ns(text: str) -> int:
    """Parse a decimal number of seconds exactly and round to nanoseconds (half to even)."""
    if not _NUMBER.match(text):
        raise TimestampError(f"not a number of seconds: {text!r}")
    try:
        value = Decimal(text.strip()) * NS_PER_S
    except InvalidOperation as exc:  # pragma: no cover (the pattern admits only numbers)
        raise TimestampError(f"not a number of seconds: {text!r}") from exc
    return int(value.to_integral_value(rounding=ROUND_HALF_EVEN))


def _calendar_ns(
    y: int, mo: int, d: int, h: int, mi: int, s: int, frac_ns: int
) -> tuple[date, int]:
    """Day and nanoseconds since the GPS epoch label, counting every day as 86 400 s."""
    try:
        day = date(y, mo, d)
    except ValueError as exc:
        raise TimestampError(f"not a calendar date: {y:04d}-{mo:02d}-{d:02d}") from exc
    if h > 23 or mi > 59 or s > 60:
        raise TimestampError(f"not a time of day: {h:02d}:{mi:02d}:{s:02d}")
    days = day.toordinal() - _GPS_EPOCH_ORDINAL
    seconds = days * SECONDS_PER_DAY + h * 3600 + mi * 60 + s
    return day, seconds * NS_PER_S + frac_ns


def utc_to_gps_ns(
    y: int,
    mo: int,
    d: int,
    h: int,
    mi: int,
    s: int,
    frac_ns: int = 0,
    leap_seconds: LeapSecondTable = BUILT_IN,
) -> int:
    """GPS nanoseconds of a UTC calendar instant.

    gps = (UTC label counted from the GPS epoch) + (GPS - UTC on that day).
    For 23:59:60 on a leap-second day the label count reaches the next
    midnight while the day's offset is still the old one, so the instant falls
    one second before the next day's 00:00:00, as it should.
    """
    if s == 60 and not (h == 23 and mi == 59 and leap_seconds.is_leap_second_day(date(y, mo, d))):
        raise TimestampError(f"{y:04d}-{mo:02d}-{d:02d}T{h:02d}:{mi:02d}:60 is not a leap second")
    day, label_ns = _calendar_ns(y, mo, d, h, mi, s, frac_ns)
    return label_ns + leap_seconds.gps_minus_utc_s(day) * NS_PER_S


def gps_ns_to_utc_text(gps_ns: int, leap_seconds: LeapSecondTable = BUILT_IN) -> str:
    """ISO 8601 UTC label of an instant, to the nanosecond, ending in ``Z``.

    The inverse of :func:`utc_to_gps_ns`; an instant inside a leap second is
    written 23:59:60. Raises LeapSecondError on or after the table's expiry
    unless the table carries the opt-in assumption (decision 0010).
    """
    day = date.fromordinal(_GPS_EPOCH_ORDINAL + gps_ns // (SECONDS_PER_DAY * NS_PER_S))
    # GPS time leads UTC, so the UTC day is the GPS day or the one before it.
    before_expiry = gps_ns < leap_seconds.expiry_gps_ns()
    if day >= leap_seconds.expires and before_expiry:
        day = date.fromordinal(day.toordinal() - 1)
    start = utc_to_gps_ns(day.year, day.month, day.day, 0, 0, 0, 0, leap_seconds)
    if gps_ns < start:
        day = date.fromordinal(day.toordinal() - 1)
        start = utc_to_gps_ns(day.year, day.month, day.day, 0, 0, 0, 0, leap_seconds)
    seconds, frac_ns = divmod(gps_ns - start, NS_PER_S)
    if seconds >= SECONDS_PER_DAY:  # the leap second at the end of the day
        clock = f"23:59:{60 + seconds - SECONDS_PER_DAY:02d}"
    else:
        clock = f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
    return f"{day.isoformat()}T{clock}.{frac_ns:09d}Z"


def gps_label_to_gps_ns(y: int, mo: int, d: int, h: int, mi: int, s: int, frac_ns: int = 0) -> int:
    """GPS nanoseconds of a GPS calendar label (GPS time has no leap seconds)."""
    if s == 60:
        raise TimestampError("GPS time has no leap seconds: second 60 is not valid")
    return _calendar_ns(y, mo, d, h, mi, s, frac_ns)[1]


def datetime_to_gps_ns(instant: datetime, leap_seconds: LeapSecondTable = BUILT_IN) -> int:
    """GPS nanoseconds of a timezone-aware UTC datetime (for example a scenario epoch)."""
    if instant.tzinfo is None or instant.utcoffset() != UTC.utcoffset(None):
        raise TimestampError(f"expected a UTC datetime, got {instant!r}")
    return utc_to_gps_ns(
        instant.year,
        instant.month,
        instant.day,
        instant.hour,
        instant.minute,
        instant.second,
        instant.microsecond * 1000,
        leap_seconds,
    )


def unix_seconds_to_gps_ns(unix_ns: int, leap_seconds: LeapSecondTable = BUILT_IN) -> int:
    """GPS nanoseconds of a Unix (POSIX) time, given in nanoseconds since 1970-01-01."""
    days, rem_ns = divmod(unix_ns, SECONDS_PER_DAY * NS_PER_S)
    day = date.fromordinal(_UNIX_EPOCH_ORDINAL + days)
    label_ns = (day.toordinal() - _GPS_EPOCH_ORDINAL) * SECONDS_PER_DAY * NS_PER_S + rem_ns
    return label_ns + leap_seconds.gps_minus_utc_s(day) * NS_PER_S


def parse_iso(text: str, base: TimeBase, leap_seconds: LeapSecondTable = BUILT_IN) -> int:
    """GPS nanoseconds of an ISO 8601 label in a UTC or GPS time base."""
    match = _ISO.match(text)
    if match is None:
        raise TimestampError(f"not an ISO 8601 timestamp: {text!r}")
    y, mo, d, h, mi, sec = (int(match[k]) for k in ("y", "mo", "d", "h", "mi", "s"))
    frac = match["f"] or ""
    frac_ns = int(frac.ljust(9, "0")) if frac else 0
    if base is TimeBase.UTC:
        return utc_to_gps_ns(y, mo, d, h, mi, sec, frac_ns, leap_seconds)
    if base is TimeBase.GPS:
        if match["zone"]:
            raise TimestampError(
                f"{text!r} names UTC ({match['zone']}) but the log's time base is GPS"
            )
        return gps_label_to_gps_ns(y, mo, d, h, mi, sec, frac_ns)
    raise TimestampError("boot-relative times are seconds since boot, not ISO 8601 labels")


def parse_log_times(
    values: Sequence[str],
    base: TimeBase,
    time_format: TimeFormat,
    *,
    weeks: Sequence[str] | None = None,
    boot_epoch_gps_ns: int | None = None,
    clock_offset_ns: int = 0,
    leap_seconds: LeapSecondTable = BUILT_IN,
) -> IntArray:
    """Convert a column of log timestamps to GPS nanoseconds.

    Raises :class:`TimestampError` naming the row (0-based) of the first
    timestamp that cannot be read.
    """
    if base is TimeBase.BOOT:
        if time_format is not TimeFormat.SECONDS:
            raise TimestampError("a boot-relative log gives seconds since boot")
        if boot_epoch_gps_ns is None:
            raise TimestampError("a boot-relative log needs the UTC instant of boot")
    if time_format is TimeFormat.GPS_WEEK_SECONDS:
        if base is not TimeBase.GPS:
            raise TimestampError("GPS week and seconds of week need the GPS time base")
        if weeks is None or len(weeks) != len(values):
            raise TimestampError("GPS week and seconds of week need a week column")
    out = np.empty(len(values), dtype=np.int64)
    for row, text in enumerate(values):
        try:
            if time_format is TimeFormat.ISO8601:
                ns = parse_iso(text, base, leap_seconds)
            elif time_format is TimeFormat.GPS_WEEK_SECONDS:
                assert weeks is not None
                week_text = weeks[row].strip()
                if not week_text.isdigit():
                    raise TimestampError(f"not a GPS week number: {week_text!r}")
                ns = int(week_text) * SECONDS_PER_WEEK * NS_PER_S + decimal_seconds_to_ns(text)
            else:
                seconds_ns = decimal_seconds_to_ns(text)
                if base is TimeBase.UTC:
                    ns = unix_seconds_to_gps_ns(seconds_ns, leap_seconds)
                elif base is TimeBase.GPS:
                    ns = seconds_ns
                else:
                    assert boot_epoch_gps_ns is not None
                    ns = boot_epoch_gps_ns + seconds_ns
        except (TimestampError, ValueError) as exc:
            raise TimestampError(f"row {row}: {exc}") from exc
        out[row] = ns + clock_offset_ns
    return out


def internal_time_s(gps_ns: npt.ArrayLike, epoch_gps_ns: int) -> FloatArray:
    """Seconds from the scenario epoch on the internal (leap-second-free) timeline.

    The integer difference is exact. Below 2^53 ns (about 104 days) it converts
    to float64 exactly, and one division gives the correctly rounded seconds.
    Longer spans are split into whole seconds and nanoseconds first, so the
    result is within one unit in the last place.
    """
    diff = np.asarray(gps_ns, dtype=np.int64) - np.int64(epoch_gps_ns)
    direct = diff.astype(np.float64) / NS_PER_S
    whole, frac = np.divmod(diff, np.int64(NS_PER_S))
    split = whole.astype(np.float64) + frac.astype(np.float64) / NS_PER_S
    exact_range = np.abs(diff) < np.int64(2**53)
    result: FloatArray = np.where(exact_range, direct, split)
    return result
