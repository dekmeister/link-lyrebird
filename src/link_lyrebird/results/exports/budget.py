"""Link budget at one time (design doc 13.2; decision 0023).

The stored step nearest the requested time is used, never an interpolated one,
and the output states the step and its time. Every stored column of the row
appears: the worst and best samples' terms, the mean, and the values that
belong to the whole step.
"""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass

import numpy as np

from link_lyrebird.results.exports.data import (
    ExportError,
    FloatArray,
    RunData,
    flag_rows,
    floats,
    ints,
    number,
)
from link_lyrebird.results.table import DIMENSIONLESS, Kind
from link_lyrebird.timeline.leapseconds import LeapSecondError
from link_lyrebird.timeline.timebase import TimeBase, TimestampError, parse_iso
from link_lyrebird.units import Dimension, UnitError, parse_quantity

_STATISTIC = re.compile(r"^(?P<stem>.+?)_(?:at_)?(?P<stat>min|mean|max)_(?P<unit>[a-z]+)$")
_UNIT_TEXT = {
    "": "",
    "dbm": "dBm",
    "dbi": "dBi",
    "db": "dB",
    "m": "m",
    "s": "s",
    "k": "K",
    "rad": "deg",
}


@dataclass
class Term:
    """One line of the budget, in boundary units (angles in degrees); NaN is missing."""

    name: str
    unit: str
    worst: float = math.nan
    mean: float = math.nan
    best: float = math.nan
    step: float = math.nan


@dataclass(frozen=True)
class Budget:
    link_id: str
    requested: str
    step: int
    time_s: float
    time_utc: str
    samples: int
    terms: list[Term]
    mode: str
    flags: tuple[str, ...]


def requested_time_s(run: RunData, text: str) -> float:
    """``12.5 s`` from the epoch, or an ISO 8601 UTC instant ending in Z."""
    try:
        if text.strip().endswith("Z"):
            gps_ns = parse_iso(text, TimeBase.UTC, run.leap_seconds)
            return (gps_ns - run.epoch_gps_ns) / 1e9
        return parse_quantity(text, Dimension.DURATION)
    except (TimestampError, LeapSecondError, UnitError) as exc:
        raise ExportError(f"--at: {exc}") from exc


def nearest_step(time_s: FloatArray, analysis_step_s: float, wanted_s: float) -> int:
    """Index of the stored step nearest ``wanted_s``; a tie takes the earlier step."""
    half = analysis_step_s / 2
    if not time_s[0] - half <= wanted_s <= time_s[-1] + half:
        raise ExportError(f"{wanted_s} s is outside the run ({time_s[0]} s to {time_s[-1]} s)")
    return int(np.argmin(np.abs(time_s - wanted_s)))


def budget_at(run: RunData, link_id: str | None, at: str) -> Budget:
    """The stored step nearest ``at``; a tie takes the earlier step."""
    link = run.link(link_id)
    rows = run.rows(run.table, "link_id", str(link["id"]))
    time_s = floats(run.table, "time_s", rows)
    try:
        i = nearest_step(time_s, run.analysis_step_s, requested_time_s(run, at))
    except ExportError as exc:
        raise ExportError(f"--at {at}: {exc}") from exc
    row = rows.start + i
    terms: dict[str, Term] = {}
    for column in run.table.columns:
        if column.kind is not Kind.FLOAT64 or column.name == "time_s":
            continue
        value = float(np.asarray(column.values, dtype=np.float64)[row])
        match = _STATISTIC.match(column.name)
        stem, suffix = (
            (match["stem"], match["unit"]) if match else tuple(column.name.rsplit("_", 1))
        )
        if column.name in DIMENSIONLESS:
            stem, suffix = column.name, ""
        if suffix == "rad":
            value = math.degrees(value)
        term = terms.setdefault(stem, Term(stem, _UNIT_TEXT[suffix]))
        field = {"min": "worst", "mean": "mean", "max": "best"}[match["stat"]] if match else "step"
        setattr(term, field, value)
    mode = run.table.column("propagation_mode").values[row]
    return Budget(
        str(link["id"]),
        at,
        int(ints(run.table, "step", rows)[i]),
        float(time_s[i]),
        run.utc_or_blank(float(time_s[i])),
        int(ints(run.table, "samples", rows)[i]),
        list(terms.values()),
        "" if mode is None else str(mode),
        flag_rows(run.table, rows)[i],
    )


def budget_csv(run: RunData, budget: Budget) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "run_id",
            "link_id",
            "requested_time",
            "step",
            "step_time_s",
            "step_time_utc",
            "term",
            "unit",
            "worst",
            "mean",
            "best",
            "step_value",
        ]
    )
    head = [
        run.run_id,
        budget.link_id,
        budget.requested,
        budget.step,
        number(budget.time_s),
        budget.time_utc,
    ]
    for t in budget.terms:
        writer.writerow(
            [*head, t.name, t.unit, *(number(v) for v in (t.worst, t.mean, t.best, t.step))]
        )
    writer.writerow([*head, "samples", "", "", "", "", budget.samples])
    writer.writerow([*head, "propagation_mode", "", "", "", "", budget.mode])
    writer.writerow([*head, "flags", "", "", "", "", ";".join(budget.flags)])
    return buffer.getvalue()
