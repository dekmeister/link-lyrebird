# Test data

Small files that may be redistributed. Each entry gives the source and why
the file may be committed (CLAUDE.md rule 10).

| File | Source | Licence or status | Used by |
| --- | --- | --- | --- |
| `leap-seconds.list` | IERS Earth Orientation Centre leap-second list, "Updated through IERS Bulletin C", "File expires on 28 June 2027"; copied from the IANA time zone database (tzdata 2026f, `/usr/share/zoneinfo/leap-seconds.list`). SHA-256 `db5a895f16853b03bfc865e8d68f9fc8710ef1740e3400c701cd46a5bbbc3433` | Distributed in the public-domain IANA tz database; the data are facts published by the IERS | `tests/timeline/test_leapseconds.py` |

When the leap-second table in `src/link_lyrebird/timeline/leapseconds.py` is
updated, replace this file with the matching IERS list and update the hash.
