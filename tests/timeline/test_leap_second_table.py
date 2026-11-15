"""Leap-second tables from IERS files and the post-expiry assumption (Stage 6; decision 0010).

Oracles: the IERS leap-seconds.list in tests/data (public domain, as
distributed with the IANA tz database), whose #h integrity hash the reader
must reproduce; and synthetic "newer" files built from it, with their hash
computed by the algorithm that the first test proves against the real file.
"""

import hashlib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from link_lyrebird.timeline.leapseconds import (
    BUILT_IN,
    LeapSecondError,
    read_iers_list,
    select_table,
)
from link_lyrebird.timeline.timebase import datetime_to_gps_ns

IERS_FILE = Path(__file__).resolve().parent.parent / "data" / "leap-seconds.list"
NTP_EPOCH = date(1900, 1, 1)


def ntp(day: date) -> int:
    return (day - NTP_EPOCH).days * 86_400


def write_iers(
    path: Path, entries: list[tuple[date, int]], expires: date, *, break_hash: bool = False
) -> None:
    """Write a minimal IERS-format file with a correct (or broken) #h line."""
    updated = str(ntp(date(2026, 1, 1)))
    rows = [(str(ntp(day)), str(offset)) for day, offset in entries]
    digest = hashlib.sha1((updated + str(ntp(expires)) + "".join(a + b for a, b in rows)).encode())
    hex_digest = digest.hexdigest()
    if break_hash:
        hex_digest = ("0" if hex_digest[0] != "0" else "1") + hex_digest[1:]
    words = " ".join(hex_digest[i : i + 8] for i in range(0, 40, 8))
    lines = [f"#$\t{updated}", f"#@\t{ntp(expires)}"]
    lines += [f"{a}\t{b}\t# entry" for a, b in rows]
    lines.append(f"#h\t{words}")
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


@pytest.mark.reference
@pytest.mark.req("CONV-3.2-06")
def test_reader_matches_the_built_in_table_and_checks_the_hash() -> None:
    table = read_iers_list(IERS_FILE)
    assert table.entries == BUILT_IN.entries
    assert table.expires == BUILT_IN.expires == date(2027, 6, 28)
    assert table.sha256 == hashlib.sha256(IERS_FILE.read_bytes()).hexdigest()


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-06")
def test_refused_after_expiry_unless_assumed() -> None:
    after = BUILT_IN.expires + timedelta(days=10)
    with pytest.raises(LeapSecondError, match=r"leap_seconds\.file"):
        BUILT_IN.gps_minus_utc_s(after)
    assumed = BUILT_IN.with_assumption(True)
    assert assumed.gps_minus_utc_s(after) == 18
    # The expiry instant: 2027-06-28T00:00:00 UTC is GPS label + 18 s.
    expiry_ns = datetime_to_gps_ns(datetime(2027, 6, 27, 23, 59, 59, tzinfo=UTC)) + 1_000_000_000
    assert assumed.expiry_gps_ns() == expiry_ns
    assert assumed.assumed_after(expiry_ns)
    assert not assumed.assumed_after(expiry_ns - 1)
    assert not BUILT_IN.assumed_after(expiry_ns + 10**12)  # not opted in: never assumed
    assert assumed.describe()["assume_none_after_expiry"] is True


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-06")
def test_a_newer_file_is_used_when_it_expires_later(tmp_path: Path) -> None:
    newer = tmp_path / "newer leap-seconds.list"
    later = date(2028, 12, 28)
    write_iers(newer, list(BUILT_IN.entries), later)
    table = select_table(newer, False)
    assert table.expires == later
    assert table.source == str(newer)
    day = date(2028, 1, 1)
    assert table.gps_minus_utc_s(day) == 18
    # A file with a new (hypothetical) leap second is honoured from its date.
    with_new = [*BUILT_IN.entries, (date(2028, 7, 1), 38)]
    write_iers(newer, with_new, later)
    table = select_table(newer, False)
    assert table.gps_minus_utc_s(date(2028, 6, 30)) == 18
    assert table.gps_minus_utc_s(date(2028, 7, 1)) == 19
    assert table.is_leap_second_day(date(2028, 6, 30))
    # An older file than the built-in table is ignored in its favour.
    older = tmp_path / "older.list"
    write_iers(older, list(BUILT_IN.entries[:-1]), date(2016, 6, 28))
    with pytest.raises(LeapSecondError, match="disagree"):
        select_table(older, False)
    write_iers(older, list(BUILT_IN.entries), date(2026, 12, 28))
    assert select_table(older, True).source == "built-in"
    assert select_table(older, True).assume_none_after_expiry


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-06")
def test_bad_files_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "bad.list"
    write_iers(path, list(BUILT_IN.entries), date(2028, 12, 28), break_hash=True)
    with pytest.raises(LeapSecondError, match="integrity hash"):
        read_iers_list(path)
    path.write_text("# nothing here\n", encoding="ascii")
    with pytest.raises(LeapSecondError, match="not an IERS"):
        read_iers_list(path)
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(LeapSecondError, match="ASCII"):
        read_iers_list(path)
    path.write_text("#$ 1\n#@ 2\n#h 0\n12 x\n", encoding="ascii")
    with pytest.raises(LeapSecondError, match="line 4"):
        read_iers_list(path)
    with pytest.raises(LeapSecondError, match="cannot read"):
        read_iers_list(tmp_path / "absent.list")
    write_iers(path, [(date(1972, 1, 1), 10), (date(1973, 1, 1), 10)], date(2028, 1, 1))
    with pytest.raises(LeapSecondError, match="increase"):
        read_iers_list(path)
