"""Plots (PNG, SVG) and the link budget page (PDF) (design doc 13.2; decision 0023).

matplotlib is imported only here, inside the functions, and only through its
``Figure`` class, so no window system is touched. The files hold no time of
writing, so the same run gives the same bytes on the same installation.
Values are drawn as stored: a missing step breaks the line.
"""

from __future__ import annotations

import io
import textwrap
from typing import Any

import numpy as np

from link_lyrebird.results.exports.budget import Budget
from link_lyrebird.results.exports.data import ExportError, RunData, flag_rows, floats

SERIES = {
    "margin": ("db", "Margin, dB"),
    "rx_power": ("dbm", "Received power, dBm"),
    "snr": ("db", "SNR, dB"),
}
# Categorical slots 1 and 2 of the validated palette; the text inks are its own.
PREDICTED, MEASURED = "#257de0", "#f47230"
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"


def _save(figure: Any, run: RunData, kind: str, title: str) -> bytes:
    import matplotlib

    note = f"run_id {run.run_id}"
    by_kind: dict[str, dict[str, Any]] = {
        "png": {"Title": title, "lyrebird_run_id": run.run_id, "Software": "link-lyrebird"},
        "svg": {"Title": title, "Description": note, "Date": None, "Creator": "link-lyrebird"},
        "pdf": {"Title": title, "Keywords": note, "CreationDate": None, "ModDate": None},
    }
    metadata = by_kind[kind]
    buffer = io.BytesIO()
    with matplotlib.rc_context({"svg.hashsalt": run.run_id}):
        figure.savefig(buffer, format=kind, metadata=metadata, dpi=150)
    return buffer.getvalue()


def plot_bytes(run: RunData, link_id: str | None, series: str, kind: str) -> bytes:
    """One link's series against time, as ``png`` or ``svg``."""
    from matplotlib.figure import Figure

    link = run.link(link_id)
    unit, label = SERIES[series]
    rows = run.rows(run.table, "link_id", str(link["id"]))
    low, mean, high = (
        floats(run.table, f"{series}_{stat}_{unit}", rows) for stat in ("min", "mean", "max")
    )
    if np.isnan(mean).all():
        raise ExportError(f"link {link['id']!r} has no {series} values to plot")
    seconds = floats(run.table, "time_s", rows)
    span = float(seconds[-1] - seconds[0])
    divisor, time_unit = (
        (3600.0, "h") if span > 7200 else (60.0, "min") if span > 300 else (1.0, "s")
    )
    t = seconds / divisor
    infinite = int(np.isinf(low).sum())
    low, mean, high = (np.where(np.isinf(v), np.nan, v) for v in (low, mean, high))
    missing = np.isnan(floats(run.table, f"{series}_min_{unit}", rows))
    flagged = np.array([bool(f) for f in flag_rows(run.table, rows)], dtype=np.bool_)

    figure = Figure(figsize=(9, 4.5), layout="constrained", facecolor="white")
    axes = figure.add_subplot()
    if not np.array_equal(low, high, equal_nan=True):
        axes.fill_between(
            t, low, high, color=PREDICTED, alpha=0.2, linewidth=0, label="Predicted, min to max"
        )
    axes.plot(t, mean, color=PREDICTED, linewidth=1.6, label="Predicted, mean")
    if run.measured is not None and link.get("measured") is not None:
        quantity = link["measured"]["quantity"]
        if quantity == series:
            values = floats(
                run.measured,
                f"measured_{series}_mean_{unit}",
                run.rows(run.measured, "link_id", str(link["id"])),
            )
            axes.plot(
                t,
                values,
                linestyle="none",
                marker="o",
                markersize=3.5,
                color=MEASURED,
                label="Measured, mean per step",
            )
    if series == "margin":
        axes.axhline(0.0, color=INK, linewidth=1, linestyle="--", label="Threshold, 0 dB")
    strip = axes.get_xaxis_transform()
    half = run.analysis_step_s / divisor / 2
    for mask, color, y0, y1, text in (
        (missing, "#dddddd", 0.0, 1.0, "No prediction"),
        (flagged & ~missing, MUTED, 0.0, 0.02, "Flagged step"),
    ):
        edges = np.flatnonzero(np.diff(np.concatenate([[False], mask, [False]]).astype(np.int8)))
        for i, (a, b) in enumerate(zip(edges[::2], edges[1::2], strict=True)):
            axes.fill_between(
                [t[a] - half, t[b - 1] + half],
                y0,
                y1,
                transform=strip,
                color=color,
                linewidth=0,
                zorder=0.5,
                label=text if i == 0 else None,
            )
    axes.set_xlabel(f"Time from {run.manifest['scenario']['epoch_utc']}, {time_unit}", color=MUTED)
    axes.set_ylabel(label, color=MUTED)
    axes.grid(color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)
    axes.tick_params(colors=MUTED)
    for side, spine in axes.spines.items():
        spine.set_visible(side == "bottom")
        spine.set_color(GRID)
    title = f"{link['id']}: {label.split(',')[0].lower()}"
    axes.set_title(title, loc="left", color=INK)
    axes.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0), frameon=False, fontsize=8)
    foot = f"run {run.run_id}"
    if infinite:
        foot += f"; {infinite} step(s) fall to minus infinity and are not drawn"
    figure.supxlabel(foot, fontsize=7, color=MUTED, x=0.01, ha="left")
    return _save(figure, run, kind, f"{title} (run {run.run_id})")


def _cell(value: float) -> str:
    return "" if np.isnan(value) else f"{value:.2f}"


def budget_pdf(run: RunData, budget: Budget) -> bytes:
    """A one-page table of the budget, rounded to 0.01; the CSV has full precision."""
    from matplotlib.figure import Figure

    figure = Figure(figsize=(8.27, 11.69), facecolor="white")  # A4
    title = f"Link budget: {budget.link_id}"
    figure.text(0.07, 0.955, title, fontsize=15, color=INK)
    head = [
        f"Run {run.run_id}, scenario {run.manifest['scenario']['name']}",
        f"Requested time {budget.requested}; nearest stored step {budget.step} at "
        f"{budget.time_s} s ({budget.time_utc or 'UTC not known'}), {budget.samples} sample(s)",
        f"Propagation mode: {budget.mode or 'none'}",
        *textwrap.wrap(f"Flags: {', '.join(budget.flags) or 'none'}", 105),
        "Rounded to 0.01. Worst and best are the samples where each occurred; a blank is missing.",
    ]
    figure.text(0.07, 0.94, "\n".join(head), fontsize=8, color=MUTED, va="top", linespacing=1.5)
    axes = figure.add_axes((0.07, 0.04, 0.86, 0.80))
    axes.axis("off")
    table = axes.table(
        cellText=[
            [
                t.name.replace("_", " "),
                t.unit,
                *(_cell(v) for v in (t.worst, t.mean, t.best, t.step)),
            ]
            for t in budget.terms
        ],
        colLabels=["Term", "Unit", "Worst", "Mean", "Best", "Whole step"],
        colWidths=[0.38, 0.08, 0.135, 0.135, 0.135, 0.135],
        cellLoc="right",
        loc="upper center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1, 1.35)
    for (row, column), cell in table.get_celld().items():
        cell.visible_edges = "B"
        cell.set_edgecolor(INK if row == 0 else GRID)
        cell.get_text().set_color(INK)
        if column == 0:
            cell.get_text().set_horizontalalignment("left")
    return _save(figure, run, "pdf", f"{title} (run {run.run_id})")
