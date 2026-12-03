"""Envelope pyramids for plotting (Stage 10; design doc 11.4; decision 0022).

The expected minimum and maximum of every bin are found by looking at each of
its rows in turn, independently of the level-by-level code under test.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from link_lyrebird.results import RunFolderError, read_envelopes, read_run, write_run
from link_lyrebird.results.envelopes import MEASURED, SERIES, bin_widths, build_envelopes
from link_lyrebird.results.table import Column, Kind, ResultsTable

pytestmark = pytest.mark.req("CONV-11.4-02")


def _table(links: dict[str, np.ndarray], flags: dict[tuple[str, int], str] | None = None):  # type: ignore[no-untyped-def]
    """A results table whose series are offsets of one given array per link."""
    ids = [name for name, v in links.items() for _ in range(v.size)]
    base = np.concatenate(list(links.values()))
    step = np.concatenate([np.arange(v.size, dtype=np.int64) + 5 for v in links.values()])
    rows = [(name, i) for name, v in links.items() for i in range(v.size)]
    columns = [
        Column("link_id", Kind.STRING, np.array(ids, dtype=object)),
        Column("step", Kind.INT64, step),
        Column("time_s", Kind.FLOAT64, step * 0.5),
    ]
    for offset, (stem, unit) in enumerate(SERIES):
        columns.append(Column(f"{stem}_{unit}", Kind.FLOAT64, base + offset))
    named = flags or {}
    row_flags = tuple((named[r],) if r in named else () for r in rows)
    columns.append(Column("flags", Kind.FLAGS, row_flags))
    return ResultsTable(tuple(columns))


def _check_every_bin(table: ResultsTable, links: dict[str, np.ndarray]) -> None:
    out = build_envelopes(table)

    def get(name: str, row: int) -> object:
        return out.column(name).values[row]

    row = 0
    for name, base in links.items():
        for level, width in enumerate(bin_widths(base.size)):
            for number, first in enumerate(range(0, base.size, width)):
                window = [float(x) for x in base[first : first + width]]
                present = [x for x in window if not math.isnan(x)]
                assert (get("link_id", row), get("level", row), get("bin", row)) == (
                    name, level, number)  # fmt: skip
                assert get("steps", row) == len(window)
                assert get("missing_steps", row) == len(window) - len(present)
                assert get("first_step", row) == 5 + first
                assert get("last_step", row) == 5 + first + len(window) - 1
                assert get("time_last_s", row) == 0.5 * (5 + first + len(window) - 1)
                for offset, (stem, unit) in enumerate(SERIES):
                    low, high = get(f"{stem}_low_{unit}", row), get(f"{stem}_high_{unit}", row)
                    if present:  # exact: a minimum is one of the values
                        assert low == min(x + offset for x in present)
                        assert high == max(x + offset for x in present)
                    else:
                        assert math.isnan(low) and math.isnan(high)  # type: ignore[arg-type]
                row += 1
    assert row == out.rows


@pytest.mark.unit
def test_every_bin_holds_the_true_minimum_and_maximum() -> None:
    # PLAN.md Stage 10. 1000 rows: widths 16, 64, 256, 1024; a second, shorter link.
    rng = np.random.default_rng(3)
    long = rng.normal(-90.0, 5.0, 1000)
    long[300:340] = np.nan  # a gap wider than one bin
    long[777] = -math.inf  # an ideal pattern null: a value, not missing
    links = {"up": long, "down": rng.normal(-80.0, 5.0, 10)}
    _check_every_bin(_table(links), links)


@pytest.mark.property
@settings(max_examples=40, deadline=None)
@given(st.lists(st.one_of(st.just(math.nan), st.floats(-200, 50)), min_size=1, max_size=300))
def test_bins_are_true_for_any_series(values: list[float]) -> None:
    links = {"up": np.array(values, dtype=np.float64)}
    _check_every_bin(_table(links), links)


@pytest.mark.unit
def test_widths_grow_until_one_bin_holds_the_link() -> None:
    assert bin_widths(1) == [16]
    assert bin_widths(16) == [16]
    assert bin_widths(17) == [16, 64]
    assert bin_widths(64) == [16, 64]
    assert bin_widths(65) == [16, 64, 256]


@pytest.mark.unit
def test_a_single_step_spike_and_its_flag_reach_every_level() -> None:
    base = np.full(5000, -80.0)
    base[1234] = -140.0
    out = build_envelopes(_table({"up": base}, {("up", 1234): "spike"}))
    level = np.asarray(out.column("level").values)
    low = np.asarray(out.column("rx_power_min_low_dbm").values)
    flagged = np.array([row == ("spike",) for row in out.column("flags").values])
    for k in range(int(level.max()) + 1):
        assert np.count_nonzero(low[level == k] == -140.0) == 1
        assert np.array_equal(flagged[level == k], low[level == k] == -140.0)


@pytest.mark.unit
@pytest.mark.req("CONV-13.1-07")
def test_envelopes_are_stored_hashed_and_optional_in_old_runs(tmp_path: Path) -> None:
    table = _table({"up": np.linspace(-90, -80, 100)})
    folder = tmp_path / "run"
    write_run(folder, table, {"run_id": "abc"})
    stored = read_envelopes(folder)
    expected = build_envelopes(table)
    for column in expected.columns:
        assert list(stored.column(column.name).values) == list(column.values)
    data = (folder / "envelopes.parquet").read_bytes()
    (folder / "envelopes.parquet").write_bytes(data[:-1] + b"x")
    with pytest.raises(RunFolderError, match="does not match the hash"):
        read_envelopes(folder)
    (folder / "envelopes.parquet").unlink()
    with pytest.raises(RunFolderError, match="cannot read it"):
        read_envelopes(folder)
    # A run folder written before Stage 10: two files, and no record in the manifest.
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    del manifest["envelopes"]
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(RunFolderError, match="before envelopes"):
        read_envelopes(folder)
    assert read_run(folder)[0].rows == 100


@pytest.mark.unit
def test_envelopes_of_terms_and_measured_values() -> None:
    """ISSUE-014: measured values have envelopes; the model's own excess is excess - additive."""
    n = 40
    table = _table({"a": np.linspace(-90, -80, n), "b": np.linspace(-90, -80, n)})
    excess = np.tile(np.arange(n, dtype=np.float64), 2)
    additive = np.where(np.arange(2 * n) < n, 2.0, np.nan)  # link b has no additive model
    table = ResultsTable(
        (
            *table.columns,
            Column("model_excess_db", Kind.FLOAT64, excess),
            Column("additive_loss_db", Kind.FLOAT64, additive),
        )
    )
    step = np.asarray(table.column("step").values[n:], dtype=np.int64)
    level = np.full(n, np.nan)
    level[[17, 20]] = (-70.0, -50.0)  # both in the second bin of 16 rows
    empty = np.full(n, np.nan)
    measured = ResultsTable(
        (
            Column("link_id", Kind.STRING, np.full(n, "b", dtype=object)),
            Column("step", Kind.INT64, step),
            *(
                Column("_".join(s), Kind.FLOAT64, level if "rx_power" in s[0] else empty)
                for s in MEASURED
            ),
        )
    )
    out = build_envelopes(table, measured)
    keys = list(zip(out.column("link_id").values, out.column("level").values, strict=True))
    a, b = keys.index(("a", 0)), keys.index(("b", 0))

    def at(name: str, first: int) -> list[float]:
        return list(out.column(name).values[first : first + 3])

    assert at("primary_excess_low_db", a) == [-2.0, 14.0, 30.0]
    assert at("primary_excess_high_db", b) == [15.0, 31.0, 39.0]
    low, high = (at(f"measured_rx_power_mean_{end}_dbm", b) for end in ("low", "high"))
    assert (low[1], high[1]) == (-70.0, -50.0)
    assert np.isnan([low[0], low[2], *at("measured_rx_power_mean_low_dbm", a)]).all()
