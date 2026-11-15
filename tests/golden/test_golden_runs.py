"""Golden runs (Stage 6): stored results re-computed and compared.

The golden file for examples/free-space was recorded after the construct,
unit and e2e tests of Stage 6 passed (PLAN.md: "golden files are created only
after their contents are explained"). It is the CSV export of the in-memory
results, without the run identifier column (which changes with dependency
versions). Floats are compared within 1e-9 (PLAN.md, Platforms: the starting
cross-platform tolerance, 1e-9 dB); everything else exactly. A golden file
changes only by an explicit, explained update: regenerate with
``python tests/golden/test_golden_runs.py --update`` and say why in the commit.
"""

from __future__ import annotations

import csv
import io
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = Path(__file__).resolve().parent / "free-space-example.csv"
TOLERANCE = 1e-9


def current_csv() -> str:
    from rflink.pipeline import compute_run
    from rflink.results import results_csv
    from rflink.scenario import load_scenario

    out = compute_run(load_scenario(ROOT / "examples" / "free-space" / "scenario.yaml"))
    rows = list(csv.reader(io.StringIO(results_csv(out.table, "-"))))
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\n").writerows(row[1:] for row in rows)
    return buffer.getvalue()


@pytest.mark.golden
@pytest.mark.req("CONV-2-05")
def test_free_space_example_matches_its_golden_run() -> None:
    expected = list(csv.reader(io.StringIO(GOLDEN.read_text(encoding="utf-8"))))
    got = list(csv.reader(io.StringIO(current_csv())))
    assert got[0] == expected[0]
    assert len(got) == len(expected)
    largest = 0.0
    for g_row, e_row in zip(got[1:], expected[1:], strict=True):
        for name, g, e in zip(expected[0], g_row, e_row, strict=True):
            try:
                gf, ef = float(g), float(e)
            except ValueError:
                assert g == e, name
                continue
            if math.isnan(ef) or math.isinf(ef) or e == "":
                assert g == e, name
                continue
            largest = max(largest, abs(gf - ef))
            assert abs(gf - ef) <= TOLERANCE * max(1.0, abs(ef)), (name, g, e)
    print(f"  golden free-space example: largest difference {largest:.3e}")


if __name__ == "__main__" and "--update" in sys.argv:
    GOLDEN.write_text(current_csv(), encoding="utf-8", newline="")
    print(f"wrote {GOLDEN}")
