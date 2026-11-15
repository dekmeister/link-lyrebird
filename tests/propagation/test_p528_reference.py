"""ITU-R P.528-5 against its published validation data (Stage 7; decision 0014).

Oracles:

- The ITU-R P.528-5 data tables (supplement ZIP; see p528_tables.py). The
  table test checks every table and every (h1, h2) column at 20 distances
  from 0 to 1000 km (18 000 values, under 3 minutes on 4 cores). Owner's
  rule (2026-11-15): it is run only when the P.528 code is edited
  (``third_party/ntia-p528``, ``src/link_lyrebird/propagation/p528.py`` or
  ``tools/build_p528.py``), with ``--p528-tables``, and the full grid of
  every published row is not run.
- The example values in the NTIA README (third_party/ntia-p528/README.md,
  "Example Values").
- P.528-5 Tables 4 and 5 (Nakagami-Rice), for the one line corrected in the
  vendored source.

Tolerance for the tables: they are printed to 0.1 dB, so a correct value
lies within 0.05 dB of the printed one; 1e-9 dB more covers the rounding of
the comparison itself.
"""

from __future__ import annotations

import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest
from p528_tables import TABLE_TOLERANCE_DB, ZIP_NAME, ZIP_SOURCE, check_rows, read_tables

from link_lyrebird.propagation.p528 import call_p528

# 20 of the 1001 distances in every table and column: dense below 100 km, where
# the line-of-sight, diffraction and troposcatter regions meet (owner, 2026-11-15:
# a subset under 5 minutes instead of the full grid).
SAMPLE_DISTANCES_KM = (
    0, 1, 2, 5, 10, 20, 30, 50, 75, 100, 150, 200, 250, 300, 400, 500, 600, 700, 850, 1000,
)  # fmt: skip


def _compare(zip_path: Path, distances: tuple[float, ...]) -> None:
    tables = read_tables(zip_path)
    assert len(tables) == 50
    assert {t.p_percent for t in tables} == {1.0, 5.0, 10.0, 50.0, 95.0}
    workers = min(4, os.cpu_count() or 1)
    # spawn: no fork() from a multi-threaded test process; the same on Windows.
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=workers, mp_context=context) as pool:
        results = list(pool.map(check_rows, [(t, distances) for t in tables]))
    failures = [f for _, _, _, fs in results for f in fs]
    total = sum(c for _, c, _, _ in results)
    worst = max(w for _, _, w, _ in results)
    print(f"  P.528 vs ITU tables: {total} values, largest difference {worst:.4f} dB")
    assert not failures, f"{len(failures)} values outside 0.05 dB:\n" + "\n".join(failures[:20])


@pytest.mark.reference
@pytest.mark.req("CONV-14-12")
@pytest.mark.req("CONV-10.4-02")
def test_p528_matches_itu_tables_at_sampled_distances(
    reference_data: object, request: pytest.FixtureRequest
) -> None:
    if not request.config.getoption("--p528-tables"):
        pytest.skip(
            "ITU table check is run only when the P.528 code changes (--p528-tables; "
            "owner, 2026-11-15)"
        )
    zip_path = reference_data.path(ZIP_NAME, ZIP_SOURCE)  # type: ignore[attr-defined]
    _compare(zip_path, SAMPLE_DISTANCES_KM)


@pytest.mark.reference
@pytest.mark.req("CONV-14-12")
@pytest.mark.req("CONV-10.4-02")
@pytest.mark.parametrize(
    ("d_km", "h1", "h2", "f_mhz", "t_pol", "p", "expected"),
    [
        # third_party/ntia-p528/README.md, "Example Values" (printed to 0.1 dB).
        (15, 10, 1000, 500, 0, 50, 110.0),
        (100, 100, 15000, 3600, 0, 90, 151.6),
        (1500, 15, 10000, 5700, 0, 10, 293.4),
        (30, 8, 20000, 22000, 1, 50, 151.1),
    ],
)
def test_p528_matches_the_ntia_examples(
    d_km: float, h1: float, h2: float, f_mhz: float, t_pol: int, p: float, expected: float
) -> None:
    raw = call_p528(d_km, h1, h2, f_mhz, t_pol, p)
    assert raw.return_code == 0
    assert raw.a_db == pytest.approx(expected, abs=TABLE_TOLERANCE_DB)
