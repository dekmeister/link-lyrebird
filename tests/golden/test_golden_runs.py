"""Golden runs (Stage 6): stored results re-computed and compared.

The golden file for examples/free-space was recorded after the construct,
unit and e2e tests of Stage 6 passed (PLAN.md: "golden files are created only
after their contents are explained"). It is the CSV export of the in-memory
results, without the run identifier column (which changes with dependency
versions). Floats are compared within 1e-9 (PLAN.md, Platforms: the starting
cross-platform tolerance, 1e-9 dB); everything else exactly. A golden file
changes only by an explicit, explained update: regenerate with
``python tests/golden/test_golden_runs.py --update`` and say why in the commit.

Columns added to the results after a golden file was recorded are not part
of it. The golden file's own columns must still match exactly, and each
added column must be listed in ADDED_SINCE with the value it must take for
this scenario. Stage 7 added the slow-model columns, which are empty for a
free-space-only run, Stage 8 the terrain columns and Stage 9 the two-ray
columns, likewise empty.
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
# Columns added after the golden file was recorded (Stage 7, decision 0014),
# and the value each must have in every row of this free-space run: empty.
ADDED_SINCE = {
    "model_loss_db": "",
    "model_excess_db": "",
    "model_free_space_loss_db": "",
    "atmospheric_absorption_db": "",
    "model_distance_m": "",
    "model_tx_height_m": "",
    "model_rx_height_m": "",
    # Stage 8 (decisions 0017, 0019): terrain columns, also empty without terrain.
    "additive_loss_db": "",
    "clearance_m": "",
    "fresnel_radius_m": "",
    "propagation_mode": "",
    # Stage 13 (decision 0025): the Bullington point, empty without P.526.
    "bullington_distance_m": "",
    "bullington_nu": "",
    # Stage 9 (decision 0021): the two-ray term and the gains along the reflected ray at
    # the worst and best samples, empty without a two-ray model.
    "ground_reflection_loss_at_min_db": "",
    "tx_reflection_gain_at_min_dbi": "",
    "rx_reflection_gain_at_min_dbi": "",
    "ground_reflection_loss_at_max_db": "",
    "tx_reflection_gain_at_max_dbi": "",
    "rx_reflection_gain_at_max_dbi": "",
}


def current_csv() -> str:
    from link_lyrebird.pipeline import compute_run
    from link_lyrebird.results import results_csv
    from link_lyrebird.scenario import load_scenario

    out = compute_run(load_scenario(ROOT / "examples" / "free-space" / "scenario.yaml"))
    rows = list(csv.reader(io.StringIO(results_csv(out.table, "-"))))
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\n").writerows(row[1:] for row in rows)
    return buffer.getvalue()


@pytest.mark.golden
@pytest.mark.req("CONV-2-05")
def test_free_space_example_matches_its_golden_run() -> None:
    expected = list(csv.reader(io.StringIO(GOLDEN.read_text(encoding="utf-8"))))
    current = list(csv.reader(io.StringIO(current_csv())))
    header = current[0]
    assert [n for n in header if n not in ADDED_SINCE] == expected[0]
    assert set(header) - set(expected[0]) == set(ADDED_SINCE)
    for name, value in ADDED_SINCE.items():
        i = header.index(name)
        assert all(row[i] == value for row in current[1:]), name
    keep = [header.index(n) for n in expected[0]]
    got = [[row[i] for i in keep] for row in current]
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
