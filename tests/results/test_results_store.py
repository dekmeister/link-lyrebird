"""Results table rules, CSV export and Parquet storage (Stage 6; design doc section 13)."""

import csv
import io
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from link_lyrebird.results import Column, Kind, ResultsTable, ResultsTableError, results_csv


def table() -> ResultsTable:
    return ResultsTable(
        (
            Column("link_id", Kind.STRING, np.array(["a", "a", "b"], dtype=object)),
            Column("step", Kind.INT64, np.array([0, 1, 0], dtype=np.int64)),
            Column("rx_power_min_dbm", Kind.FLOAT64, np.array([-60.5, np.nan, -np.inf])),
            Column("range_at_min_m", Kind.FLOAT64, np.array([0.1, 1e-300, 12345.678901234567])),
            Column("flags", Kind.FLAGS, (("x",), ("missing_rx_position", "y"), ())),
        )
    )


@pytest.mark.unit
@pytest.mark.req("CONV-13.1-02")
def test_float_columns_need_a_unit_suffix() -> None:
    with pytest.raises(ResultsTableError, match="unit suffix"):
        ResultsTable((Column("rx_power", Kind.FLOAT64, np.zeros(2)),))
    with pytest.raises(ResultsTableError, match="different lengths"):
        ResultsTable(
            (Column("a_m", Kind.FLOAT64, np.zeros(2)), Column("b_m", Kind.FLOAT64, np.zeros(3)))
        )
    with pytest.raises(ResultsTableError, match="unique"):
        ResultsTable(
            (Column("a_m", Kind.FLOAT64, np.zeros(2)), Column("a_m", Kind.FLOAT64, np.zeros(2)))
        )
    with pytest.raises(ResultsTableError, match="sorted"):
        ResultsTable((Column("flags", Kind.FLAGS, (("b", "a"),)),))
    with pytest.raises(ResultsTableError, match="float64"):
        ResultsTable((Column("a_m", Kind.FLOAT64, np.zeros(2, dtype=np.float32)),))
    with pytest.raises(ResultsTableError, match="int64"):
        ResultsTable((Column("step", Kind.INT64, np.zeros(2)),))
    t = table()
    assert t.rows == 3 and t.names()[0] == "link_id"
    with pytest.raises(KeyError):
        t.column("absent")
    both = ResultsTable.concat([t, t])
    assert both.rows == 6 and both.column("flags").values[3] == ("x",)
    with pytest.raises(ResultsTableError):
        ResultsTable.concat([])


@pytest.mark.unit
@pytest.mark.req("CONV-13.2-01")
@pytest.mark.req("CONV-13.1-03")
def test_csv_carries_the_run_id_and_round_trips_exactly() -> None:
    text = results_csv(table(), "abc123")
    assert "\r" not in text
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["run_id", "link_id", "step", "rx_power_min_dbm", "range_at_min_m", "flags"]
    assert all(r[0] == "abc123" for r in rows[1:])
    assert rows[1][3] == "-60.5" and rows[2][3] == "" and rows[3][3] == "-inf"
    assert float(rows[3][4]) == 12345.678901234567  # shortest repr round-trips exactly
    assert float(rows[2][4]) == 1e-300
    assert rows[2][5] == "missing_rx_position;y" and rows[3][5] == ""


@pytest.mark.unit
@pytest.mark.req("CONV-13.1-01")
@pytest.mark.req("CONV-13.1-03")
def test_parquet_round_trip_keeps_nulls_infinities_and_metadata(
    tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    pq = core_dependency("pyarrow.parquet")
    from link_lyrebird.results.parquet import read_parquet, write_parquet

    path = tmp_path / "r ü.parquet"
    write_parquet(table(), path, {"lyrebird_run_id": "abc123"})
    back, meta = read_parquet(path)
    assert meta == {"lyrebird_run_id": "abc123"}
    assert back.names() == table().names()
    p = back.column("rx_power_min_dbm").values
    assert p[0] == -60.5 and math.isnan(p[1]) and p[2] == -np.inf
    # Null in the file itself, not a NaN or a sentinel value.
    arrow = pq.read_table(path)
    assert arrow.column("rx_power_min_dbm").null_count == 1
    assert arrow.column("range_at_min_m").null_count == 0
    assert back.column("flags").values == table().column("flags").values
    assert list(back.column("link_id").values) == ["a", "a", "b"]
    # Deterministic: the same table gives the same bytes.
    again = tmp_path / "again.parquet"
    write_parquet(table(), again, {"lyrebird_run_id": "abc123"})
    assert again.read_bytes() == path.read_bytes()
    with pytest.raises(FileExistsError):
        write_parquet(table(), path, {})
