"""Store a results table as Parquet (design doc section 13).

Imports only NumPy and pyarrow (Apache-2.0, design doc section 15), so the
storage format can be checked on its own. Float NaN becomes a Parquet null;
-inf is stored as a value. The run identifier is written into the file's
key-value metadata, so the file can be traced to its manifest (design doc
13.2). Writing is deterministic: the same table gives the same bytes.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import numpy as np

from link_lyrebird.results.table import Column, Kind, ResultsTable

_COMPRESSION = "zstd"


def _pyarrow() -> tuple[Any, Any]:
    try:
        pa = importlib.import_module("pyarrow")
        pq = importlib.import_module("pyarrow.parquet")
    except ImportError as exc:  # pragma: no cover - environment problem
        raise RuntimeError(
            "pyarrow is required to store results as Parquet (design doc 13); "
            "install the core dependencies with pip install -e ."
        ) from exc
    return pa, pq


def write_parquet(table: ResultsTable, path: Path, metadata: dict[str, str]) -> None:
    """Write ``table`` to ``path`` (which must not exist)."""
    pa, pq = _pyarrow()
    arrays = []
    fields = []
    for column in table.columns:
        if column.kind is Kind.FLOAT64:
            values = np.asarray(column.values, dtype=np.float64)
            array = pa.array(values, type=pa.float64(), mask=np.isnan(values))
        elif column.kind is Kind.INT64:
            array = pa.array(np.asarray(column.values, dtype=np.int64), type=pa.int64())
        elif column.kind is Kind.STRING:
            array = pa.array(
                [None if v is None else str(v) for v in column.values], type=pa.string()
            )
        else:
            array = pa.array([list(row) for row in column.values], type=pa.list_(pa.string()))
        arrays.append(array)
        meta = {b"description": column.description.encode()} if column.description else None
        fields.append(pa.field(column.name, array.type, nullable=True, metadata=meta))
    schema = pa.schema(fields, metadata={k.encode(): v.encode() for k, v in metadata.items()})
    with path.open("xb") as handle:
        pq.write_table(
            pa.Table.from_arrays(arrays, schema=schema),
            handle,
            compression=_COMPRESSION,
            use_dictionary=False,
            write_statistics=True,
        )


def read_parquet(path: Path) -> tuple[ResultsTable, dict[str, str]]:
    """Read a results file written by :func:`write_parquet`."""
    pa, pq = _pyarrow()
    arrow = pq.read_table(path)
    columns: list[Column] = []
    for field in arrow.schema:
        data = arrow.column(field.name).combine_chunks()
        description = (field.metadata or {}).get(b"description", b"").decode()
        if pa.types.is_floating(field.type):
            values = data.to_numpy(zero_copy_only=False).astype(np.float64)
            columns.append(Column(field.name, Kind.FLOAT64, values, description))
        elif pa.types.is_integer(field.type):
            ints = np.asarray(data.to_numpy(zero_copy_only=False), dtype=np.int64)
            columns.append(Column(field.name, Kind.INT64, ints, description))
        elif pa.types.is_list(field.type):
            rows = tuple(tuple(row) for row in data.to_pylist())
            columns.append(Column(field.name, Kind.FLAGS, rows, description))
        else:
            strings = np.array(data.to_pylist(), dtype=object)
            columns.append(Column(field.name, Kind.STRING, strings, description))
    metadata = {k.decode(): v.decode() for k, v in (arrow.schema.metadata or {}).items()}
    return ResultsTable(tuple(columns)), metadata
