"""Columnar results in memory (design doc section 13).

A :class:`ResultsTable` is an ordered set of typed columns, one row per link
per analysis step. It needs only NumPy, so it can be built, compared and
exported to CSV without the Parquet library; :mod:`link_lyrebird.results.parquet`
stores it.

Rules checked when a table is built:

- Every float column holds a physical quantity, and its name ends in a unit
  suffix from design doc section 3 (``rx_power_min_dbm``, ``range_at_min_m``).
- Missing values are NaN in float columns and None in text columns, and are
  stored as nulls, never as zeros or sentinels. -inf is a value (a real null
  in a pattern), not missing.
- ``flags`` is a list of flag names per row, sorted, empty when none apply.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

import numpy as np
import numpy.typing as npt

UNIT_SUFFIXES = ("_m", "_s", "_hz", "_rad", "_w", "_dbm", "_dbi", "_db", "_k")


DIMENSIONLESS = frozenset(
    {"body_to_ned_qx", "body_to_ned_qy", "body_to_ned_qz", "body_to_ned_qw", "bullington_nu"}
)
"""Float columns with no unit: quaternion components (decision 0023) and the diffraction
parameter (decision 0025). Every other needs a suffix."""


class Kind(Enum):
    STRING = "string"
    INT64 = "int64"
    FLOAT64 = "float64"
    FLAGS = "list<string>"


@dataclass(frozen=True)
class Column:
    name: str
    kind: Kind
    values: npt.NDArray[np.generic] | tuple[tuple[str, ...], ...]
    description: str = ""

    def __len__(self) -> int:
        return len(self.values)


class ResultsTableError(ValueError):
    """A results table breaks a storage rule; the message names the column."""


@dataclass(frozen=True)
class ResultsTable:
    columns: tuple[Column, ...]

    def __post_init__(self) -> None:
        names = [c.name for c in self.columns]
        if len(set(names)) != len(names):
            raise ResultsTableError("column names must be unique")
        lengths = {len(c) for c in self.columns}
        if len(lengths) > 1:
            raise ResultsTableError(f"columns have different lengths: {sorted(lengths)}")
        for column in self.columns:
            if column.kind is Kind.FLOAT64:
                if not (column.name.endswith(UNIT_SUFFIXES) or column.name in DIMENSIONLESS):
                    raise ResultsTableError(
                        f"float column {column.name!r} must end in a unit suffix "
                        f"({', '.join(UNIT_SUFFIXES)}; design doc 3)"
                    )
                if not isinstance(column.values, np.ndarray) or column.values.dtype != np.float64:
                    raise ResultsTableError(f"column {column.name!r} must be float64")
            elif column.kind is Kind.INT64:
                if not isinstance(column.values, np.ndarray) or column.values.dtype != np.int64:
                    raise ResultsTableError(f"column {column.name!r} must be int64")
            elif column.kind is Kind.FLAGS and (
                not isinstance(column.values, tuple)
                or any(list(row) != sorted(set(row)) for row in set(column.values))
            ):
                raise ResultsTableError(f"column {column.name!r}: flags are sorted and unique")

    @property
    def rows(self) -> int:
        return len(self.columns[0]) if self.columns else 0

    def column(self, name: str) -> Column:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(name)

    def names(self) -> list[str]:
        return [c.name for c in self.columns]

    @staticmethod
    def concat(tables: Sequence[ResultsTable]) -> ResultsTable:
        """Stack tables with identical columns, in order."""
        if not tables:
            raise ResultsTableError("nothing to concatenate")
        first = tables[0]
        out: list[Column] = []
        for i, column in enumerate(first.columns):
            parts = [t.columns[i] for t in tables]
            if any(p.name != column.name or p.kind is not column.kind for p in parts):
                raise ResultsTableError("tables to concatenate must have the same columns")
            if column.kind is Kind.FLAGS:
                values: npt.NDArray[np.generic] | tuple[tuple[str, ...], ...] = tuple(
                    row for p in parts for row in p.values
                )
            else:
                values = np.concatenate([np.asarray(p.values) for p in parts])
            out.append(Column(column.name, column.kind, values, column.description))
        return ResultsTable(tuple(out))
