"""Leap-second table (Stage 4; design doc section 3.2).

Reference: IERS Earth Orientation Centre, leap-seconds.list, "Updated through
IERS Bulletin C", "File expires on 28 June 2027", as distributed with the IANA
time zone database (tzdata 2026f). A copy is in tests/data (public-domain
distribution; see tests/data/README.md). Each data line gives the instant
(seconds since 1900-01-01, NTP epoch) from which TAI - UTC takes a value.
"""

from datetime import date, timedelta
from pathlib import Path

import pytest

from link_lyrebird.timeline.leapseconds import (
    TABLE_EXPIRES,
    TAI_MINUS_UTC,
    LeapSecondError,
    gps_minus_utc_s,
    is_leap_second_day,
    tai_minus_utc_s,
)

IERS_FILE = Path(__file__).resolve().parent.parent / "data" / "leap-seconds.list"
NTP_EPOCH = date(1900, 1, 1)


def _parse_iers() -> tuple[list[tuple[date, int]], date]:
    entries: list[tuple[date, int]] = []
    expires: date | None = None
    for line in IERS_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("#@"):
            expires = NTP_EPOCH + timedelta(seconds=int(line.split()[1]))
        elif line and not line.startswith("#"):
            seconds, offset = line.split()[:2]
            entries.append((NTP_EPOCH + timedelta(seconds=int(seconds)), int(offset)))
    assert expires is not None
    return entries, expires


@pytest.mark.reference
@pytest.mark.req("CONV-3.2-01")
def test_table_matches_the_iers_list() -> None:
    entries, expires = _parse_iers()
    assert list(TAI_MINUS_UTC) == entries
    assert expires == TABLE_EXPIRES


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-01")
def test_gps_minus_utc() -> None:
    # Design doc 3.2: "GPS leads UTC by a whole number of leap seconds (18 s at
    # the time of writing)". GPS = TAI - 19 s, so GPS - UTC was 0 on 1980-01-06.
    assert gps_minus_utc_s(date(2026, 11, 15)) == 18
    assert gps_minus_utc_s(date(2017, 1, 1)) == 18
    assert gps_minus_utc_s(date(2016, 12, 31)) == 17
    assert gps_minus_utc_s(date(1980, 1, 6)) == 0
    assert tai_minus_utc_s(date(1972, 6, 30)) == 10


@pytest.mark.unit
def test_leap_second_days() -> None:
    assert is_leap_second_day(date(2016, 12, 31))
    assert is_leap_second_day(date(2015, 6, 30))
    assert not is_leap_second_day(date(2016, 12, 30))
    assert not is_leap_second_day(date(2026, 6, 30))


@pytest.mark.unit
def test_outside_the_table_is_refused() -> None:
    with pytest.raises(LeapSecondError, match="before 1972"):
        tai_minus_utc_s(date(1971, 12, 31))
    with pytest.raises(LeapSecondError, match="expiry"):
        tai_minus_utc_s(TABLE_EXPIRES)
    assert tai_minus_utc_s(TABLE_EXPIRES - timedelta(days=1)) == 37
