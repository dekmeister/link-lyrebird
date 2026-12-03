"""Minimum and maximum envelopes for plotting long runs (design doc 11.4; decision 0022).

A timeline plot over hours must not load every step. For each link the run's
rows are grouped into bins of 16, 64, 256, ... consecutive rows, until one bin
holds the whole link, and each bin stores the smallest and largest value of
every plotted series (``_low_`` and ``_high_``). A narrow peak therefore never
disappears when a plot is zoomed out, as it would if rows were dropped.

The table has one row per link per level per bin:

- ``link_id``, ``level`` (0 is the finest), ``bin`` (0 is the first);
- ``first_step``, ``last_step``, ``time_first_s``, ``time_last_s``: the rows covered;
- ``steps``: how many rows; ``missing_steps``: how many have no received power;
- ``<series>_low_<unit>``, ``<series>_high_<unit>`` for each series in SERIES:
  over the rows that have a value, null if none has. ``missing_steps`` says
  whether the bin has a gap, so a viewer need not draw over it unmarked;
- the same for each budget term in TERMS that the table holds, and for the measured
  values per step, if the run has any (decision 0025);
- ``flags``: every flag on any row of the bin (design doc 10.2).

Nothing is interpolated or averaged. The table is for display; numbers are read
from the results file.
"""

from __future__ import annotations

from itertools import pairwise

import numpy as np
import numpy.typing as npt

from link_lyrebird.results.table import Column, Kind, ResultsTable

BASE_ROWS = 16
"""Rows per bin at level 0."""
FACTOR = 4
"""Bins of one level per bin of the next."""
SERIES: tuple[tuple[str, str], ...] = tuple(
    (f"{quantity}_{stat}", unit)
    for quantity, unit in (("rx_power", "dbm"), ("snr", "db"), ("margin", "db"))
    for stat in ("min", "mean", "max")
)
"""Plotted series, as (stem, unit) of a results column."""

MEASURED: tuple[tuple[str, str], ...] = tuple(
    (f"measured_{quantity}_{stat}", unit)
    for quantity, unit in (("rx_power", "dbm"), ("snr", "db"))
    for stat in ("min", "mean", "max")
)
"""Columns of the measured table, as (stem, unit)."""
TERMS: tuple[tuple[str, str], ...] = (
    ("tx_power", "dbm"),
    ("tx_feeder_loss", "db"),
    ("rx_feeder_loss", "db"),
    ("primary_excess", "db"),
    ("additive_loss", "db"),
    *(
        (f"{stem}_at_{end}", unit)
        for end in ("min", "max")
        for stem, unit in (
            ("tx_gain", "dbi"),
            ("rx_gain", "dbi"),
            ("polarisation_loss", "db"),
            ("free_space_loss", "db"),
            ("basic_loss", "db"),
            ("ground_reflection_loss", "db"),
        )
    ),
)
"""Budget terms, as (stem, unit). All are results columns except ``primary_excess_db``."""

Flags = tuple[str, ...]
FloatArray = npt.NDArray[np.float64]


def primary_excess_db(
    excess_db: npt.ArrayLike, additive_db: npt.ArrayLike
) -> npt.NDArray[np.float64]:
    """The primary model's loss over free space: model_excess_db less the additive models'.

    A missing additive loss means the link has no additive model.
    """
    additive = np.asarray(additive_db, dtype=np.float64)
    return np.asarray(excess_db, dtype=np.float64) - np.where(np.isnan(additive), 0.0, additive)


def bin_widths(rows: int) -> list[int]:
    """Rows per bin at each level: 16, 64, ... up to the first that holds every row."""
    widths = [BASE_ROWS]
    while widths[-1] < rows:
        widths.append(widths[-1] * FACTOR)
    return widths


def _union(flags: tuple[Flags, ...]) -> Flags:
    distinct = set(flags)
    return tuple(sorted({name for row in distinct for name in row}))


def _link_levels(
    table: ResultsTable, first: int, last: int, extra: dict[tuple[str, str], FloatArray]
) -> list[dict[str, object]]:
    """The levels of the link whose rows are [first, last): column name -> values."""

    def floats(name: str) -> npt.NDArray[np.float64]:
        return np.asarray(table.column(name).values[first:last], dtype=np.float64)

    n = last - first
    step = np.asarray(table.column("step").values[first:last], dtype=np.int64)
    time_s = floats("time_s")
    missing = np.isnan(floats("rx_power_min_dbm")).astype(np.int64)
    flags = table.column("flags").values
    assert isinstance(flags, tuple)
    low = {series: floats("_".join(series)) for series in SERIES}
    low |= {series: values[first:last] for series, values in extra.items()}
    high = dict(low)
    row_flags: tuple[Flags, ...] = flags[first:last]
    levels: list[dict[str, object]] = []
    covered = 1  # rows per entry of low, high, missing and row_flags
    for level, width in enumerate(bin_widths(n)):
        # Each level is formed from the one below: the minimum of minima is exact.
        group = width // covered
        starts = np.arange(0, missing.size, group)
        low = {k: np.fmin.reduceat(v, starts) for k, v in low.items()}  # fmin ignores NaN
        high = {k: np.fmax.reduceat(v, starts) for k, v in high.items()}
        missing = np.add.reduceat(missing, starts)
        row_flags = tuple(_union(row_flags[i : i + group]) for i in starts.tolist())
        covered = width
        begin = np.arange(0, n, width)
        end = np.minimum(begin + width, n) - 1
        values: dict[str, object] = {
            "level": np.full(begin.size, level, dtype=np.int64),
            "bin": np.arange(begin.size, dtype=np.int64),
            "first_step": step[begin],
            "last_step": step[end],
            "steps": (end - begin + 1).astype(np.int64),
            "missing_steps": missing,
            "time_first_s": time_s[begin],
            "time_last_s": time_s[end],
            "flags": row_flags,
        }
        for stem, unit in low:
            values[f"{stem}_low_{unit}"] = low[(stem, unit)]
            values[f"{stem}_high_{unit}"] = high[(stem, unit)]
        levels.append(values)
    return levels


def _extra_series(
    table: ResultsTable, measured: ResultsTable | None
) -> dict[tuple[str, str], FloatArray]:
    """TERMS and MEASURED on the rows of ``table``, where the run has them."""
    held = {c.name: c.values for c in table.columns if c.kind is Kind.FLOAT64}
    if "model_excess_db" in held and "additive_loss_db" in held:
        held["primary_excess_db"] = primary_excess_db(
            held["model_excess_db"],
            held["additive_loss_db"],
        )
    extra = {
        series: np.asarray(held["_".join(series)], dtype=np.float64)
        for series in TERMS
        if "_".join(series) in held
    }
    if measured is not None:
        keys = [
            list(zip(t.column("link_id").values, t.column("step").values, strict=True))
            for t in (table, measured)
        ]
        row_of = {key: i for i, key in enumerate(keys[0])}
        rows = np.array([row_of[key] for key in keys[1]], dtype=np.int64)
        for series in MEASURED:
            values = np.full(table.rows, np.nan)
            values[rows] = np.asarray(measured.column("_".join(series)).values, dtype=np.float64)
            extra[series] = values
    return extra


def build_envelopes(table: ResultsTable, measured: ResultsTable | None = None) -> ResultsTable:
    """The envelope table of a results table (see the module docstring).

    Each link's rows must be consecutive and in step order, as a run stores them.
    """
    extra = _extra_series(table, measured)
    links = np.asarray(table.column("link_id").values, dtype=object)
    edges = [0, *(np.flatnonzero(links[1:] != links[:-1]) + 1).tolist(), links.size]
    parts: list[dict[str, object]] = []
    for first, last in pairwise(edges):
        if first == last:
            continue
        for values in _link_levels(table, first, last, extra):
            size = len(values["flags"])  # type: ignore[arg-type]
            parts.append({"link_id": np.full(size, links[first], dtype=object), **values})
    if not parts:
        raise ValueError("no rows to build envelopes from")
    columns: list[Column] = []
    integers = {"level", "bin", "first_step", "last_step", "steps", "missing_steps"}
    for name in [k for k in parts[0] if k != "flags"]:
        stacked = np.concatenate([np.asarray(part[name]) for part in parts])
        kind = (
            Kind.STRING if name == "link_id" else Kind.INT64 if name in integers else Kind.FLOAT64
        )
        columns.append(Column(name, kind, stacked))
    rows = tuple(row for part in parts for row in part["flags"])  # type: ignore[attr-defined]
    columns.append(Column("flags", Kind.FLAGS, rows))
    return ResultsTable(tuple(columns))
