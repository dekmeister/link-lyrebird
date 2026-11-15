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
metres). Update the table and its test data from a newer IERS file. A
scenario may name a newer IERS file, or opt in to assuming that no leap
second was added after the expiry (:class:`LeapSecondTable`; decision 0010).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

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


@dataclass(frozen=True)
class LeapSecondTable:
    """TAI - UTC by UTC day, valid until an expiry date (design doc 3.2; decision 0010).

    - ``entries``: (first UTC day with the new offset, TAI - UTC in seconds).
    - ``expires``: first UTC day the table does not cover.
    - ``assume_none_after_expiry``: the scenario's opt-in assumption that no
      leap second was added after the expiry. Days on or after the expiry then
      take the last offset instead of being refused, and every result that
      depends on them is flagged.
    - ``source``: where the table came from (``built-in`` or a file path), and
      ``sha256`` of that file, for the run manifest.
    """

    entries: tuple[tuple[date, int], ...]
    expires: date
    source: str
    sha256: str | None = None
    assume_none_after_expiry: bool = False

    def tai_minus_utc_s(self, day: date) -> int:
        """TAI - UTC in seconds during a UTC day."""
        if day < self.entries[0][0]:
            raise LeapSecondError(
                f"{day.isoformat()} is before 1972; UTC then had no whole-second offset from TAI"
            )
        if day >= self.expires and not self.assume_none_after_expiry:
            raise LeapSecondError(
                f"{day.isoformat()} is on or after the leap-second table's expiry "
                f"({self.expires.isoformat()}, {self.source}); name a newer IERS "
                "leap-seconds.list in the scenario (scenario.leap_seconds.file), or opt in to "
                "assuming no leap second was added after the expiry "
                "(scenario.leap_seconds.assume_none_after_expiry: true)"
            )
        offset = self.entries[0][1]
        for start, value in self.entries:
            if day >= start:
                offset = value
            else:
                break
        return offset

    def gps_minus_utc_s(self, day: date) -> int:
        """GPS - UTC in seconds during a UTC day (18 s since 2017-01-01)."""
        return self.tai_minus_utc_s(day) + GPS_MINUS_TAI_S

    def is_leap_second_day(self, day: date) -> bool:
        """True if a leap second (23:59:60) was inserted at the end of this UTC day."""
        return self.tai_minus_utc_s(day + timedelta(days=1)) > self.tai_minus_utc_s(day)

    def expiry_gps_ns(self) -> int:
        """GPS nanoseconds of 00:00:00 UTC on the expiry day.

        Exact: the offset in force just before the expiry is known, and none can
        take effect at the expiry instant itself without being in the table.
        """
        days = (self.expires - date(1980, 1, 6)).days
        return (days * 86_400 + self.entries[-1][1] + GPS_MINUS_TAI_S) * 1_000_000_000

    def assumed_after(self, gps_ns: int) -> bool:
        """True if an instant depends on the no-new-leap-second assumption."""
        return self.assume_none_after_expiry and gps_ns >= self.expiry_gps_ns()

    def describe(self) -> dict[str, object]:
        """What the run manifest records about the table."""
        return {
            "source": self.source,
            "sha256": self.sha256,
            "expires": self.expires.isoformat(),
            "last_entry": [self.entries[-1][0].isoformat(), self.entries[-1][1]],
            "assume_none_after_expiry": self.assume_none_after_expiry,
        }

    def with_assumption(self, assume: bool) -> LeapSecondTable:
        return replace(self, assume_none_after_expiry=assume)


BUILT_IN = LeapSecondTable(entries=TAI_MINUS_UTC, expires=TABLE_EXPIRES, source="built-in")

_NTP_EPOCH = date(1900, 1, 1)


def read_iers_list(path: Path) -> LeapSecondTable:
    """Read an IERS ``leap-seconds.list`` file and check its integrity hash.

    File format (from the file's own header): ``#$`` gives the last update and
    ``#@`` the expiry, both in NTP seconds since 1900-01-01; each data line
    gives an NTP instant and TAI - UTC from then on; ``#h`` is a SHA-1 hash,
    in five hex words, of the update and expiry values followed by every data
    line's two numbers, concatenated without white space (IERS
    ``bul/bulc/ntp/sources/README``; checked against the IANA copy in
    tests/data). A file whose hash does not match is refused.
    """
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise LeapSecondError(f"{path}: cannot read: {exc.strerror or exc}") from exc
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError as exc:
        raise LeapSecondError(f"{path}: not an IERS leap-seconds.list (not ASCII text)") from exc
    updated: str | None = None
    expires: str | None = None
    hash_words: list[str] | None = None
    rows: list[tuple[str, str]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        fields = line.split()
        if line.startswith("#$") and len(fields) >= 2:
            updated = fields[1]
        elif line.startswith("#@") and len(fields) >= 2:
            expires = fields[1]
        elif line.startswith("#h"):
            hash_words = fields[1:]
        elif line.strip() and not line.startswith("#"):
            if len(fields) < 2 or not fields[0].isdigit() or not fields[1].isdigit():
                raise LeapSecondError(f"{path}: line {number}: expected 'NTP-seconds TAI-UTC'")
            rows.append((fields[0], fields[1]))
    if updated is None or expires is None or hash_words is None or not rows:
        raise LeapSecondError(
            f"{path}: not an IERS leap-seconds.list (needs #$, #@, #h lines and data lines)"
        )
    digest = hashlib.sha1(  # the file's own integrity check, not a security hash
        (updated + expires + "".join(a + b for a, b in rows)).encode("ascii")
    ).hexdigest()
    if digest != "".join(word.rjust(8, "0") for word in hash_words).lower():
        raise LeapSecondError(f"{path}: the file's #h integrity hash does not match its contents")
    entries = tuple((_NTP_EPOCH + timedelta(seconds=int(ntp)), int(offset)) for ntp, offset in rows)
    for (_, a), (_, b) in pairwise(entries):
        if b <= a:
            raise LeapSecondError(f"{path}: TAI - UTC must increase from entry to entry")
    return LeapSecondTable(
        entries=entries,
        expires=_NTP_EPOCH + timedelta(seconds=int(expires)),
        source=str(path),
        sha256=hashlib.sha256(data).hexdigest(),
    )


def select_table(file: Path | None, assume_none_after_expiry: bool) -> LeapSecondTable:
    """The table a scenario uses (decision 0010, owner amendment 1).

    A named file is used when it expires later than the built-in table and
    agrees with it on every entry the built-in table has; otherwise the
    built-in table is used. The assumption switch applies to whichever is used.
    """
    table = BUILT_IN
    if file is not None:
        supplied = read_iers_list(file)
        if supplied.entries[: len(BUILT_IN.entries)] != BUILT_IN.entries:
            raise LeapSecondError(
                f"{file}: its leap seconds disagree with the built-in IERS table up to "
                f"{BUILT_IN.expires.isoformat()}"
            )
        if supplied.expires > BUILT_IN.expires:
            table = supplied
    return table.with_assumption(assume_none_after_expiry)


def tai_minus_utc_s(day: date) -> int:
    """TAI - UTC in seconds during a UTC day, from the built-in table."""
    return BUILT_IN.tai_minus_utc_s(day)


def gps_minus_utc_s(day: date) -> int:
    """GPS - UTC in seconds during a UTC day (18 s since 2017-01-01), built-in table."""
    return BUILT_IN.gps_minus_utc_s(day)


def is_leap_second_day(day: date) -> bool:
    """True if a leap second (23:59:60) was inserted at the end of this UTC day."""
    return BUILT_IN.is_leap_second_day(day)
