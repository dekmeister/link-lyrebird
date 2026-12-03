"""Predicted against measured levels (design doc 14; decision 0023).

Per step, residual = measured minus predicted, in dB, so a positive bias means
the link was better than predicted. Both sides are means over the same window
taken in linear units (watts, or the SNR as a ratio).

The summary's bias, RMS error and standard deviation are then formed over the
residuals in dB. This is the one place dB values are averaged (the owner's
ruling in decision 0023): a residual is a ratio, and these are the statistics
model errors are normally stated in. The standard deviation divides by n, so
rms^2 = bias^2 + std^2.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from typing import Any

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

UNITS = {"rx_power": "dbm", "snr": "db"}


@dataclass(frozen=True)
class Comparison:
    link_id: str
    quantity: str
    step: FloatArray
    time_s: FloatArray
    predicted: FloatArray
    """Step mean, dBm for rx_power, dB for snr."""
    measured: FloatArray
    samples: FloatArray
    flags: tuple[tuple[str, ...], ...]

    @property
    def status(self) -> list[str]:
        """``compared``, or why a step was left out of the statistics."""
        out = []
        for p, m in zip(self.predicted.tolist(), self.measured.tolist(), strict=True):
            if math.isnan(m):
                out.append("no_measurement")
            elif math.isnan(p):
                out.append("no_prediction")
            elif math.isinf(p) or math.isinf(m):
                out.append("infinite")
            else:
                out.append("compared")
        return out

    @property
    def residual_db(self) -> FloatArray:
        """Measured minus predicted; NaN where the step is not compared."""
        ok = np.array([s == "compared" for s in self.status], dtype=np.bool_)
        out = np.full(self.predicted.size, np.nan)
        out[ok] = self.measured[ok] - self.predicted[ok]
        return out


def comparisons(run: RunData) -> list[Comparison]:
    """One per link that declares measured data."""
    if run.measured is None:
        raise ExportError(
            f"{run.folder}: no link declares measured data (links[].measured in the scenario)"
        )
    out = []
    for link in run.links:
        if link.get("measured") is None:
            continue
        link_id, quantity = str(link["id"]), str(link["measured"]["quantity"])
        unit = UNITS[quantity]
        a = run.rows(run.table, "link_id", link_id)
        b = run.rows(run.measured, "link_id", link_id)
        if not np.array_equal(ints(run.table, "step", a), ints(run.measured, "step", b)):
            raise ExportError(f"{run.folder}: measured steps of {link_id!r} do not match")
        out.append(
            Comparison(
                link_id,
                quantity,
                ints(run.table, "step", a).astype(np.float64),
                floats(run.table, "time_s", a),
                floats(run.table, f"{quantity}_mean_{unit}", a),
                floats(run.measured, f"measured_{quantity}_mean_{unit}", b),
                ints(run.measured, "measured_samples", b).astype(np.float64),
                flag_rows(run.table, a),
            )
        )
    return out


def statistics(one: Comparison) -> dict[str, Any]:
    """Residual statistics of one link, with the steps left out counted by reason."""
    status = one.status
    residual = one.residual_db
    r = residual[~np.isnan(residual)].tolist()
    n = len(r)
    result: dict[str, Any] = {
        "link_id": one.link_id,
        "quantity": one.quantity,
        "residual": "measured minus predicted, dB; step means formed in linear units",
        "statistics": "formed over the per-step residuals in dB (decision 0023)",
        "steps": len(status),
        "steps_compared": n,
        "steps_compared_with_flags": sum(
            1 for s, f in zip(status, one.flags, strict=True) if s == "compared" and f
        ),
        **{
            f"steps_excluded_{reason}": status.count(reason)
            for reason in ("no_measurement", "no_prediction", "infinite")
        },
        "bias_db": None,
        "rms_error_db": None,
        "standard_deviation_db": None,
        "lowest_residual_db": None,
        "highest_residual_db": None,
    }
    if n:
        bias = math.fsum(r) / n
        result["bias_db"] = bias
        result["rms_error_db"] = math.sqrt(math.fsum(x * x for x in r) / n)
        result["standard_deviation_db"] = math.sqrt(math.fsum((x - bias) ** 2 for x in r) / n)
        result["lowest_residual_db"] = min(r)
        result["highest_residual_db"] = max(r)
    return result


def comparison_csv(run: RunData, items: list[Comparison]) -> str:
    """Every step of every measured link; ``level`` is dBm for rx_power and dB for snr."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "run_id",
            "link_id",
            "step",
            "time_s",
            "quantity",
            "unit",
            "predicted_mean",
            "measured_mean",
            "measured_minus_predicted_db",
            "measured_samples",
            "status",
            "flags",
        ]
    )
    for one in items:
        unit = {"dbm": "dBm", "db": "dB"}[UNITS[one.quantity]]
        residual, status = one.residual_db, one.status
        for i in range(len(status)):
            writer.writerow(
                [
                    run.run_id,
                    one.link_id,
                    int(one.step[i]),
                    number(one.time_s[i]),
                    one.quantity,
                    unit,
                    number(one.predicted[i]),
                    number(one.measured[i]),
                    number(residual[i]),
                    int(one.samples[i]),
                    status[i],
                    ";".join(one.flags[i]),
                ]
            )
    return buffer.getvalue()
