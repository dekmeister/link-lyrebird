"""Outage intervals (design doc 13.2; decision 0023).

A step is below when its margin is strictly less than the threshold (-inf
included). An interval is a maximal run of such steps, from the start of the
first step's window to the end of the last one's: [(k1 - 1/2) s, (k2 + 1/2) s).
Crossing times are therefore known to one analysis step and are never
interpolated. A missing step is neither good nor bad: missing steps form
intervals of their own (kind ``no_data``) and end any outage beside them.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from link_lyrebird.results.exports.data import FloatArray, RunData, floats, ints, number, runs_of

HEADER = [
    "run_id",
    "link_id",
    "kind",
    "start_s",
    "end_s",
    "duration_s",
    "start_utc",
    "end_utc",
    "steps",
    "before",
    "after",
    "lowest_margin_db",
    "threshold_db",
    "statistic",
]


@dataclass(frozen=True)
class Interval:
    kind: str
    """``outage`` or ``no_data``."""
    start_s: float
    end_s: float
    duration_s: float
    steps: int
    before: str
    """What precedes it: ``above`` (the threshold), ``below``, ``no_data`` or ``run_edge``."""
    after: str
    lowest_margin_db: float
    """NaN for no_data."""


def outage_intervals(
    step: npt.NDArray[np.int64], margin_db: FloatArray, analysis_step_s: float, threshold_db: float
) -> list[Interval]:
    """Intervals below the threshold and intervals with no data, in time order."""
    states = [
        "no_data" if np.isnan(m) else "below" if m < threshold_db else "above"
        for m in margin_db.tolist()
    ]
    runs = runs_of(states)
    out: list[Interval] = []
    for i, (first, last, state) in enumerate(runs):
        if state == "above":
            continue
        out.append(
            Interval(
                kind="outage" if state == "below" else "no_data",
                start_s=(int(step[first]) - 0.5) * analysis_step_s,
                end_s=(int(step[last - 1]) + 0.5) * analysis_step_s,
                duration_s=(last - first) * analysis_step_s,
                steps=last - first,
                before=str(runs[i - 1][2]) if i else "run_edge",
                after=str(runs[i + 1][2]) if i + 1 < len(runs) else "run_edge",
                lowest_margin_db=float(margin_db[first:last].min())
                if state == "below"
                else float("nan"),
            )
        )
    return out


def outages_csv(run: RunData, statistic: str, threshold_db: float) -> str:
    """One row per interval per link; ``statistic`` is min, mean or max."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    for link in run.links:
        rows = run.rows(run.table, "link_id", str(link["id"]))
        for x in outage_intervals(
            ints(run.table, "step", rows),
            floats(run.table, f"margin_{statistic}_db", rows),
            run.analysis_step_s,
            threshold_db,
        ):
            writer.writerow(
                [
                    run.run_id,
                    link["id"],
                    x.kind,
                    number(x.start_s),
                    number(x.end_s),
                    number(x.duration_s),
                    run.utc_or_blank(x.start_s),
                    run.utc_or_blank(x.end_s),
                    x.steps,
                    x.before,
                    x.after,
                    number(x.lowest_margin_db),
                    number(threshold_db),
                    statistic,
                ]
            )
    return buffer.getvalue()
