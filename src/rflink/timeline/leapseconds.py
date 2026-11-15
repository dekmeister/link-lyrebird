"""Leap seconds: TAI - UTC and GPS - UTC (design doc section 3.2).

The table is the IERS list of leap seconds (IERS Earth Orientation Centre,
``leap-seconds.list``, updated through IERS Bulletin C; the copy distributed
with the IANA time zone database). Each entry is the first UTC day on which
TAI - UTC takes the new value. The test suite compares this table, entry by
entry, with the copy of the IERS file in ``tests/data``.

GPS time is TAI - 19 s exactly (the offset when GPS time began on
1980-01-06), so GPS - UTC = (TAI - UTC) - 19 s: 18 s since 2017-01-01.

The table is only valid until its expiry date. A UTC instant on or after the
expiry is refused, because a leap second announced after the table was made
would be silently missed (a one-second error moves an aircraft by tens of
metres). Update the table and its test data from a newer IERS file.
"""

from __future__ import annotations

from datetime import date

# (first UTC day with the new offset, TAI - UTC in seconds), from the IERS list.
TAI_MINUS_UTC: tuple[tuple[date, int], ...] = (
    (date(1972, 1, 1), 10),
    (date(1972, 7, 1), 11),
    (date(1973, 1, 1), 12),
    (date(1974, 1, 1), 13),
    (date(1975, 1, 1), 14),
    (date(1976, 1, 1), 15),
    (date(1977, 1, 1), 16),
    (date(1978, 1, 1), 17),
    (date(1979, 1, 1), 18),
    (date(1980, 1, 1), 19),
    (date(1981, 7, 1), 20),
    (date(1982, 7, 1), 21),
    (date(1983, 7, 1), 22),
    (date(1985, 7, 1), 23),
    (date(1988, 1, 1), 24),
    (date(1990, 1, 1), 25),
    (date(1991, 1, 1), 26),
    (date(1992, 7, 1), 27),
    (date(1993, 7, 1), 28),
    (date(1994, 7, 1), 29),
    (date(1996, 1, 1), 30),
    (date(1997, 7, 1), 31),
    (date(1999, 1, 1), 32),
    (date(2006, 1, 1), 33),
    (date(2009, 1, 1), 34),
    (date(2012, 7, 1), 35),
    (date(2015, 7, 1), 36),
    (date(2017, 1, 1), 37),
)
# "File expires on 28 June 2027" (IERS leap-seconds.list).
TABLE_EXPIRES = date(2027, 6, 28)
# GPS time began at 1980-01-06T00:00:00 UTC, when TAI - UTC was 19 s.
GPS_MINUS_TAI_S = -19


class LeapSecondError(ValueError):
    """A UTC instant is outside the range the leap-second table covers."""


def tai_minus_utc_s(day: date) -> int:
    """TAI - UTC in seconds during a UTC day."""
    if day < TAI_MINUS_UTC[0][0]:
        raise LeapSecondError(
            f"{day.isoformat()} is before 1972; UTC then had no whole-second offset from TAI"
        )
    if day >= TABLE_EXPIRES:
        raise LeapSecondError(
            f"{day.isoformat()} is on or after the leap-second table's expiry "
            f"({TABLE_EXPIRES.isoformat()}); a newer IERS leap-second list is needed"
        )
    offset = TAI_MINUS_UTC[0][1]
    for start, value in TAI_MINUS_UTC:
        if day >= start:
            offset = value
        else:
            break
    return offset


def gps_minus_utc_s(day: date) -> int:
    """GPS - UTC in seconds during a UTC day (18 s since 2017-01-01)."""
    return tai_minus_utc_s(day) + GPS_MINUS_TAI_S


def is_leap_second_day(day: date) -> bool:
    """True if a leap second (23:59:60) was inserted at the end of this UTC day."""
    from datetime import timedelta

    return tai_minus_utc_s(day + timedelta(days=1)) > tai_minus_utc_s(day)
