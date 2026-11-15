"""CSV export of a results table (design doc section 13.2).

One header row, then one row per link per analysis step. The first column
is the run identifier, so every exported file can be traced to its manifest.
Floats are written with Python's shortest round-trip representation, so the
values re-read exactly; a missing value is an empty cell; -inf is ``-inf``;
flags are joined with ``;``. Output is UTF-8 with ``\\n`` line ends on every
platform, so the same run gives the same bytes everywhere.
"""

from __future__ import annotations

import csv
import io
import math

from link_lyrebird.results.table import Kind, ResultsTable


def _cell(kind: Kind, value: object) -> str:
    if kind is Kind.FLOAT64:
        x = float(value)  # type: ignore[arg-type]
        return "" if math.isnan(x) else repr(x)
    if kind is Kind.FLAGS:
        return ";".join(value)  # type: ignore[arg-type]
    return "" if value is None else str(value)


def results_csv(table: ResultsTable, run_id: str) -> str:
    """The CSV text of ``table`` with ``run_id`` in the first column."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["run_id", *table.names()])
    for i in range(table.rows):
        writer.writerow([run_id, *(_cell(c.kind, c.values[i]) for c in table.columns)])
    return buffer.getvalue()
