# Test data

Small files that may be redistributed. Each entry gives the source and why
the file may be committed (CLAUDE.md rule 10).

| File | Source | Licence or status | Used by |
| --- | --- | --- | --- |
| `leap-seconds.list` | IERS Earth Orientation Centre leap-second list, "Updated through IERS Bulletin C", "File expires on 28 June 2027"; copied from the IANA time zone database (tzdata 2026f, `/usr/share/zoneinfo/leap-seconds.list`). SHA-256 `db5a895f16853b03bfc865e8d68f9fc8710ef1740e3400c701cd46a5bbbc3433` | Distributed in the public-domain IANA tz database; the data are facts published by the IERS | `tests/timeline/test_leapseconds.py` |
| `hfss/two_freq.ffd` | Written by hand for the tests: an HFSS far-field layout (theta 3 by phi 2, two frequencies) whose values follow the closed form in `tests/ingest/test_hfss_ffd.py` | Original to this project (Apache-2.0); no third-party data | `tests/ingest/test_hfss_ffd.py` |
| `hfss/no_freq.ffd` | Written by hand for the tests: the T04 layout (scientific-notation header, no frequency lines), theta 3 by phi 1; values in the same test module | Original to this project (Apache-2.0); no third-party data | `tests/ingest/test_hfss_ffd.py` |
| `ntia_itm/p2p.csv`, `ntia_itm/pfls.csv` | NTIA/ITS ITM release v1.4 (https://github.com/NTIA/itm/releases/tag/v1.4), repository root: five point-to-point test cases and their PFL profiles. SHA-256 `49d58a3d63f91f7103d9b9edaf14793ac5080fc5ba914d79ce6c9c840ccc1341`, `a149390714ed4e25344ed1e27042b67387e96c5bf438c39d575453db6ccdfa10` | US government work (NTIA LICENSE.md: not subject to copyright in the US; worldwide right to distribute) | `tests/propagation/test_itm_reference.py` |
| `ntia_itm/i_p2ptls.txt`, `ntia_itm/pfl.txt`, `ntia_itm/o_p2ptls.txt` | NTIA/ITS ITM release v1.4, `cmd_examples/`: one point-to-point case with its terrain and the driver's output with intermediate values. SHA-256 `3cf38e2fa5aeb28078145445714afcf4c14df3dd7fca220fa90e84d11391412c`, `d09a9595a8fd78a1969a611df3ada826a604da79a71e69f62b94242a422600c7`, `72d25eabdff0592b2f16f47a4c05a37bc9cd647ef5b9058a3d1d045b70edccd5` | As above | `tests/propagation/test_itm_reference.py` |
| `ntia_itm/wiki-ITM-python.qmd` | NTIA propagation-library-wiki, `models/ITM/python.qmd` at commit `1d9fc65e58b5e0a1cdc5396e6e034a0f514453fa` (https://github.com/NTIA/propagation-library-wiki): ITM examples with full-precision results; the source of ITM's defaults (decision 0021). SHA-256 `c8283a640cfd3fac417c63e9e88d4c99be208d00e5e3da0195480332b9836f4b` | US government work (the wiki's LICENSE.md: Title 17 USC section 105) | `tests/propagation/test_itm_reference.py`, `src/link_lyrebird/propagation/itm.py` (defaults) |
| `czml/` | CZML JSON schema from https://github.com/AnalyticalGraphicsInc/czml-writer at commit `cb7c39c8f4691f1f6d45e142f82ce70b54d849ec`: the folder `Schema/` without its examples and npm files, unmodified. SHA-256 over the sorted `sha256sum` lines of the JSON files: `67ed6e1d0237f4e0a04a2d1a7f78e565d986f68191783abca4571d993cee0ee2` | Apache-2.0 (`czml/LICENSE.md`) | `tests/results/test_exports.py` |

When the leap-second table in `src/link_lyrebird/timeline/leapseconds.py` is
updated, replace this file with the matching IERS list and update the hash.
