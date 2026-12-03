"""Parquet time series: the results with the run identifier as the first column."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from link_lyrebird.results.exports.data import ExportError, RunData
from link_lyrebird.results.parquet import write_parquet
from link_lyrebird.results.table import Column, Kind, ResultsTable


def export_parquet(run: RunData, out: Path) -> None:
    ids = np.full(run.table.rows, run.run_id, dtype=object)
    table = ResultsTable((Column("run_id", Kind.STRING, ids, "run"), *run.table.columns))
    try:
        write_parquet(table, out, {"lyrebird_run_id": run.run_id})
    except FileExistsError:
        raise ExportError(f"{out}: already exists; an export never overwrites a file") from None
    except OSError as exc:
        raise ExportError(f"{out}: {exc.strerror or exc}") from exc
