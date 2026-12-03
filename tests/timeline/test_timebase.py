"""Time bases and the internal timeline (Stage 4; design doc section 3.2).

Expected values are calendar arithmetic done here with Python's ``date``
(which has no leap seconds) plus GPS - UTC from design doc 3.2 (18 s from
2017-01-01; 17 s during 2016), never output of the code under test.
"""

from datetime import UTC, date, datetime

import numpy as np
import pytest

from link_lyrebird.timeline.leapseconds import BUILT_IN, LeapSecondError
from link_lyrebird.timeline.timebase import (
    NS_PER_S,
    TimeBase,
    TimeFormat,
    TimestampError,
    datetime_to_gps_ns,
    decimal_seconds_to_ns,
    gps_ns_to_utc_text,
    internal_time_s,
    parse_iso,
    parse_log_times,
    utc_to_gps_ns,
)

GPS_EPOCH = date(1980, 1, 6)


def days_since_gps_epoch(day: date) -> int:
    return (day - GPS_EPOCH).days


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-01")
def test_gps_epoch_is_zero() -> None:
    assert utc_to_gps_ns(1980, 1, 6, 0, 0, 0) == 0
    assert datetime_to_gps_ns(datetime(1980, 1, 6, tzinfo=UTC)) == 0


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-01")
@pytest.mark.req("CONV-3.2-02")
def test_same_labels_as_gps_and_as_utc_differ_by_the_leap_offset() -> None:
    labels = ["2026-03-01T12:00:00.000", "2026-03-01T12:00:00.010", "2026-03-01T12:00:01.500"]
    as_gps = parse_log_times(labels, TimeBase.GPS, TimeFormat.ISO8601)
    as_utc = parse_log_times(labels, TimeBase.UTC, TimeFormat.ISO8601)
    # A label read as UTC is 18 s later on the GPS scale than the same label read
    # as GPS time (GPS leads UTC by 18 s in 2026). Exactly, in integers.
    assert np.array_equal(as_utc - as_gps, np.full(3, 18 * NS_PER_S))
    epoch = datetime_to_gps_ns(datetime(2026, 3, 1, 12, 0, tzinfo=UTC))
    diff = internal_time_s(as_utc, epoch) - internal_time_s(as_gps, epoch)
    assert np.array_equal(diff, np.full(3, 18.0))
    # In 2016 the offset was 17 s.
    old = parse_log_times(["2016-06-01T00:00:00"], TimeBase.UTC, TimeFormat.ISO8601)
    old_gps = parse_log_times(["2016-06-01T00:00:00"], TimeBase.GPS, TimeFormat.ISO8601)
    assert int(old[0] - old_gps[0]) == 17 * NS_PER_S


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-01")
def test_utc_calendar_against_hand_count() -> None:
    # 2017-01-01T00:00:00Z: whole days since 1980-01-06 x 86 400 s, plus 18 s.
    expected = (days_since_gps_epoch(date(2017, 1, 1)) * 86400 + 18) * NS_PER_S
    assert utc_to_gps_ns(2017, 1, 1, 0, 0, 0) == expected
    # Unix time 1483228800 is the same instant (17 167 days after 1970-01-01).
    assert (date(2017, 1, 1) - date(1970, 1, 1)).days * 86400 == 1483228800
    unix = parse_log_times(["1483228800"], TimeBase.UTC, TimeFormat.SECONDS)
    assert int(unix[0]) == expected


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-01")
def test_the_internal_timeline_has_no_leap_seconds() -> None:
    # Across the leap second at the end of 2016: 23:59:59, 23:59:60 and
    # 00:00:00 UTC are one second apart each on the internal timeline.
    labels = ["2016-12-31T23:59:59Z", "2016-12-31T23:59:60Z", "2017-01-01T00:00:00Z"]
    gps = parse_log_times(labels, TimeBase.UTC, TimeFormat.ISO8601)
    assert np.array_equal(np.diff(gps), np.array([NS_PER_S, NS_PER_S]))
    epoch = datetime_to_gps_ns(datetime(2016, 12, 31, 23, 59, 0, tzinfo=UTC))
    assert internal_time_s(gps, epoch).tolist() == [59.0, 60.0, 61.0]
    # Second 60 exists only on leap-second days, and never in GPS time.
    with pytest.raises(TimestampError, match="not a leap second"):
        parse_log_times(["2016-12-30T23:59:60Z"], TimeBase.UTC, TimeFormat.ISO8601)
    with pytest.raises(TimestampError, match="no leap seconds"):
        parse_log_times(["2016-12-31T23:59:60"], TimeBase.GPS, TimeFormat.ISO8601)


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-02")
def test_gps_numeric_formats() -> None:
    # Week 2400, 3600.25 s into the week: 2400 x 604800 + 3600.25 s.
    week = parse_log_times(["3600.25"], TimeBase.GPS, TimeFormat.GPS_WEEK_SECONDS, weeks=["2400"])
    assert int(week[0]) == (2400 * 604800 + 3600) * NS_PER_S + 250_000_000
    seconds = parse_log_times(["1451606418.5"], TimeBase.GPS, TimeFormat.SECONDS)
    assert int(seconds[0]) == 1451606418 * NS_PER_S + 500_000_000


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-02")
@pytest.mark.req("CONV-3.2-03")
def test_boot_relative_times_and_clock_offset() -> None:
    boot = datetime(2026, 5, 1, 8, 0, 0, tzinfo=UTC)
    boot_ns = datetime_to_gps_ns(boot)
    plain = parse_log_times(
        ["0", "12.5"], TimeBase.BOOT, TimeFormat.SECONDS, boot_epoch_gps_ns=boot_ns
    )
    assert plain.tolist() == [boot_ns, boot_ns + 12_500_000_000]
    # A clock offset is added: true time = log time + offset (decision 0010).
    shifted = parse_log_times(
        ["0", "12.5"],
        TimeBase.BOOT,
        TimeFormat.SECONDS,
        boot_epoch_gps_ns=boot_ns,
        clock_offset_ns=-250_000_000,
    )
    assert (shifted - plain).tolist() == [-250_000_000, -250_000_000]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("values", "base", "fmt", "kwargs", "message"),
    [
        (["2026-01-01T00:00:00Z"], TimeBase.GPS, TimeFormat.ISO8601, {}, "names UTC"),
        (["2026-01-01T00:00:00"], TimeBase.BOOT, TimeFormat.ISO8601, {}, "seconds since boot"),
        (["1"], TimeBase.BOOT, TimeFormat.SECONDS, {}, "instant of boot"),
        (["1"], TimeBase.UTC, TimeFormat.GPS_WEEK_SECONDS, {"weeks": ["1"]}, "GPS time base"),
        (["1"], TimeBase.GPS, TimeFormat.GPS_WEEK_SECONDS, {}, "week column"),
        (["1"], TimeBase.GPS, TimeFormat.GPS_WEEK_SECONDS, {"weeks": ["x"]}, "not a GPS week"),
        (["2026-02-30T00:00:00"], TimeBase.UTC, TimeFormat.ISO8601, {}, "not a calendar date"),
        (["2026-01-01T24:00:00"], TimeBase.UTC, TimeFormat.ISO8601, {}, "not a time of day"),
        (["2026-01-01"], TimeBase.UTC, TimeFormat.ISO8601, {}, "not an ISO 8601"),
        (["2026-01-01T00:00:00.1234567890"], TimeBase.UTC, TimeFormat.ISO8601, {}, "not an ISO"),
        (["0", "abc"], TimeBase.GPS, TimeFormat.SECONDS, {}, "row 1: not a number"),
        (["1971-01-01T00:00:00"], TimeBase.UTC, TimeFormat.ISO8601, {}, "before 1972"),
        (["2028-01-01T00:00:00"], TimeBase.UTC, TimeFormat.ISO8601, {}, "expiry"),
    ],
)  # fmt: skip
def test_unreadable_timestamps(
    values: list[str], base: TimeBase, fmt: TimeFormat, kwargs: dict[str, object], message: str
) -> None:
    with pytest.raises(TimestampError, match=message):
        parse_log_times(values, base, fmt, **kwargs)  # type: ignore[arg-type]


@pytest.mark.unit
def test_decimal_seconds_are_exact() -> None:
    assert decimal_seconds_to_ns("0.1") == 100_000_000
    assert decimal_seconds_to_ns("1451606418.123456789") == 1451606418_123456789
    # Beyond nanoseconds: rounded half to even.
    assert decimal_seconds_to_ns("0.0000000005") == 0
    assert decimal_seconds_to_ns("0.0000000015") == 2
    assert decimal_seconds_to_ns("-2.5") == -2_500_000_000
    assert decimal_seconds_to_ns("1e3") == 1000 * NS_PER_S
    with pytest.raises(TimestampError):
        decimal_seconds_to_ns("nan")


@pytest.mark.unit
def test_internal_time_keeps_precision_over_long_spans() -> None:
    # Ten years after the epoch plus 1 ns: the integer difference is exact and
    # the result is the float64 nearest to it.
    epoch = 0
    ten_years_ns = 315_360_000 * NS_PER_S + 1
    t = internal_time_s(np.array([ten_years_ns, -NS_PER_S // 2]), epoch)
    assert t[0] == 315_360_000.000000001
    assert t[1] == -0.5


@pytest.mark.unit
def test_epoch_must_be_utc() -> None:
    with pytest.raises(TimestampError, match="UTC datetime"):
        datetime_to_gps_ns(datetime(2026, 1, 1))


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-01")
def test_utc_labels_are_the_inverse_of_reading_them() -> None:
    """Labels round-trip on both sides of the leap second that ended 2016 and up to the
    built-in table's expiry (2027-06-28), where GPS's calendar day is already the next one."""
    for text in (
        "1980-01-06T00:00:00.000000000Z",
        "2016-12-31T23:59:59.999999999Z",
        "2016-12-31T23:59:60.500000000Z",
        "2017-01-01T00:00:00.000000000Z",
        "2026-01-01T12:34:56.000000001Z",
        "2027-06-27T23:59:59.000000000Z",
    ):
        assert gps_ns_to_utc_text(parse_iso(text, TimeBase.UTC)) == text
    last = parse_iso("2027-06-27T23:59:59Z", TimeBase.UTC)
    with pytest.raises(LeapSecondError, match="expiry"):
        gps_ns_to_utc_text(last + NS_PER_S)
    assumed = BUILT_IN.with_assumption(True)
    assert gps_ns_to_utc_text(last + NS_PER_S, assumed) == "2027-06-28T00:00:00.000000000Z"
