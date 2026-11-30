"""Which heights should P.528 receive in the composite? A reproducible study (decision 0019).

The composite method (decisions 0017, 0019) gives P.528 two terminal heights
and adds a P.526-16 section 4.5 terrain excess over a reference profile. This
script compares three ways of choosing those heights over four synthetic
terrain shapes, so the choice can be revisited (ISSUE-012):

- ``msl``: heights above mean sea level; reference profile 0 m (decision 0017
  as first built; decision 0014 item 5).
- ``ground``: heights above the DEM directly under each antenna; reference
  profile the straight line between the two ground points.
- ``fitted``: heights above the smooth surface fitted by P.526-16 eqs 58 to 64;
  reference profile that surface (decision 0019, the option in use).

Every option applies the troposcatter rule of decision 0019: no terrain excess
when P.528's mode is troposcatter.

What each option is compared with:

- Flat plateau: the exact answer, P.528 for the same antenna heights above a
  sea-level surface (flat ground at any height is the same geometry).
- Valley to plateau, knoll under the station, ridge mid-path: there is no exact
  answer. The yardstick is free space along the true ray plus P.528's
  atmospheric absorption plus the full P.526-16 section 4.5 loss of the real
  profile. It is a sanity check, not a truth: section 4.5 is a terrestrial
  method, and it has no troposcatter, so cases where an option's P.528 is in
  troposcatter mode are reported separately and not used to judge it.

Real validation needs measured data (Stage 11) or a full-wave reference.

Usage: python tools/composite_height_study.py [--output docs/composite-height-study.md]
Needs the P.528 library (python tools/build_p528.py). Takes about a minute.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from link_lyrebird.geometry.clearance import clearance, effective_radius_m
from link_lyrebird.propagation.p526 import Ground, fitted_surface, general_path_loss
from link_lyrebird.propagation.p528 import call_p528

A_E_M = effective_radius_m(4.0 / 3.0)
GROUND = Ground(permittivity=15.0, conductivity_s_per_m=0.005, polarisation="vertical")
P528_POLARISATION = 1  # vertical
TIME_PERCENT = 50.0
SPACING_M = 50.0
OPTIONS = ("msl", "ground", "fitted")
SHAPES = ("plateau", "valley_to_plateau", "knoll_under_station", "ridge_mid_path")
SHAPE_TEXT = {
    "plateau": "flat plateau 1 000 m above sea level along the whole path",
    "valley_to_plateau": "0 m for the first 40 % of the path, rising linearly to 2 000 m "
    "by 60 %, then flat",
    "knoll_under_station": "an 80 m triangular knoll (half width 300 m) with the ground "
    "station on its top, 0 m elsewhere",
    "ridge_mid_path": "a 300 m triangular ridge (half width 1 km) at mid-path, 0 m elsewhere",
}


@dataclass(frozen=True)
class Grid:
    frequencies_mhz: tuple[float, ...] = (400.0, 1350.0, 5000.0)
    distances_km: tuple[float, ...] = (5.0, 20.0, 50.0, 100.0, 200.0)
    ground_antenna_agl_m: tuple[float, ...] = (2.0, 15.0, 50.0)
    aircraft_agl_m: tuple[float, ...] = (100.0, 300.0, 1000.0, 3000.0)


def profile_for(shape: str, length_m: float) -> tuple[np.ndarray, np.ndarray]:
    """(distance from the ground station, height above sea level), 50 m spacing."""
    x = np.arange(0.0, length_m + 1e-9, SPACING_M)
    if x[-1] < length_m:
        x = np.append(x, length_m)
    if shape == "plateau":
        h = np.full(x.size, 1000.0)
    elif shape == "valley_to_plateau":
        h = 2000.0 * np.clip((x / length_m - 0.4) / 0.2, 0.0, 1.0)
    elif shape == "knoll_under_station":
        h = np.clip(80.0 * (1.0 - x / 300.0), 0.0, None)
    elif shape == "ridge_mid_path":
        h = np.clip(300.0 * (1.0 - np.abs(x - length_m / 2.0) / 1000.0), 0.0, None)
    else:
        raise ValueError(shape)
    return x, h


def _p528(d_km: float, h1: float, h2: float, f_mhz: float):  # type: ignore[no-untyped-def]
    low, high = sorted((h1, h2))
    if low < 1.5:  # P.528-5's lower height limit: no result
        return None
    return call_p528(d_km, low, high, f_mhz, P528_POLARISATION, TIME_PERCENT)


def composite_total(
    option: str, x: np.ndarray, h: np.ndarray, hts: float, hrs: float, f_mhz: float
) -> tuple[float, str] | None:
    """Composite basic transmission loss (dB) and P.528's mode for one option."""
    f_hz = f_mhz * 1e6
    actual = general_path_loss(x, h, hts, hrs, A_E_M, f_hz, GROUND)
    if option == "msl":
        h1, h2 = hts, hrs
        reference = np.zeros_like(h)
    elif option == "ground":
        h1, h2 = hts - h[0], hrs - h[-1]
        reference = h[0] + (h[-1] - h[0]) * x / x[-1]
    elif option == "fitted":
        hst, hsr = fitted_surface(x, h, hts, hrs)
        h1, h2 = hts - hst, hrs - hsr
        reference = hst + (hsr - hst) * x / x[-1]
    else:
        raise ValueError(option)
    result = _p528(x[-1] / 1000.0, h1, h2, f_mhz)
    if result is None:
        return None
    ref = general_path_loss(x, reference, hts, hrs, A_E_M, f_hz, GROUND)
    excess = 0.0 if result.mode == "troposcatter" else max(actual.loss_db - ref.loss_db, 0.0)
    return result.a_db + excess, str(result.mode)


def compared_value(shape: str, x: np.ndarray, h: np.ndarray, hts: float, hrs: float,
                   hg: float, ha: float, f_mhz: float) -> float:  # fmt: skip
    """The exact answer (plateau) or the yardstick (other shapes); see the module docstring."""
    if shape == "plateau":
        exact = _p528(x[-1] / 1000.0, hg, ha, f_mhz)
        assert exact is not None
        return float(exact.a_db)
    at_msl = _p528(x[-1] / 1000.0, hts, hrs, f_mhz)
    assert at_msl is not None
    actual = general_path_loss(x, h, hts, hrs, A_E_M, f_mhz * 1e6, GROUND)
    return float(at_msl.a_fs_db + at_msl.a_a_db + actual.loss_db)


def run(grid: Grid) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for f in grid.frequencies_mhz:
        for dk in grid.distances_km:
            for shape in SHAPES:
                x, h = profile_for(shape, dk * 1000.0)
                for hg in grid.ground_antenna_agl_m:
                    for ha in grid.aircraft_agl_m:
                        hts, hrs = float(h[0]) + hg, float(h[-1]) + ha
                        clear = clearance(x, h, hts, hrs, f * 1e6, A_E_M)
                        row: dict[str, object] = {
                            "shape": shape, "f_mhz": f, "distance_km": dk,
                            "ground_antenna_agl_m": hg, "aircraft_agl_m": ha,
                            "clear": bool(clear.worst_fraction >= 0.6),
                            "compared_db": compared_value(shape, x, h, hts, hrs, hg, ha, f),
                        }  # fmt: skip
                        for option in OPTIONS:
                            total = composite_total(option, x, h, hts, hrs, f)
                            row[option] = None if total is None else total[0]
                            row[option + "_mode"] = None if total is None else total[1]
                        rows.append(row)
    return rows


def _summary(rows: list[dict[str, object]], option: str) -> str:
    errors = [
        float(r[option]) - float(r["compared_db"])  # type: ignore[arg-type]
        for r in rows
        if r[option] is not None
    ]
    if not errors:
        return "none"
    e = np.asarray(errors)
    return f"{np.max(np.abs(e)):.1f} (median {np.median(e):+.1f}, n = {e.size})"


def report(rows: list[dict[str, object]], grid: Grid) -> str:
    lines = [
        "# Composite height study",
        "",
        "Generated by `tools/composite_height_study.py` (decision 0019, ISSUE-012). Do not "
        "edit by hand; rerun the script.",
        "",
        "Error = option's composite loss minus the compared value, dB (positive: the option "
        "predicts more loss). Largest |error| per cell, with the median error.",
        "",
        f"Grid: f = {list(grid.frequencies_mhz)} MHz; d = {list(grid.distances_km)} km; "
        f"ground antenna {list(grid.ground_antenna_agl_m)} m and aircraft "
        f"{list(grid.aircraft_agl_m)} m above the ground beneath them; vertical "
        "polarisation, eps = 15, sigma = 5 mS/m, k = 4/3, P.528 at 50 %.",
        "",
        "Shapes:",
        "",
    ]
    lines += [f"- `{s}`: {SHAPE_TEXT[s]}." for s in SHAPES]
    lines += [
        "",
        "The plateau is compared with its exact answer; the other shapes with the yardstick "
        "described in the script (free space + absorption + P.526-16 section 4.5). Obstructed "
        "cases where an option's P.528 is in troposcatter are left out of that option's "
        "obstructed figure, because the yardstick has no troposcatter.",
        "",
        "| Shape | Paths | " + " | ".join(OPTIONS) + " |",
        "| --- | --- | " + " | ".join("---" for _ in OPTIONS) + " |",
    ]
    for shape in SHAPES:
        mine = [r for r in rows if r["shape"] == shape]
        for label, keep in (("clear", True), ("obstructed", False)):
            cells = []
            for option in OPTIONS:
                chosen = [
                    r for r in mine
                    if r["clear"] is keep and (keep or r[option + "_mode"] != "troposcatter")
                ]  # fmt: skip
                cells.append(_summary(chosen, option))
            lines.append(f"| {shape} | {label} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "Cases in troposcatter (obstructed, P.528 mode troposcatter; no terrain excess added): "
        + ", ".join(
            f"{o} {sum(1 for r in rows if not r['clear'] and r[o + '_mode'] == 'troposcatter')}"
            for o in OPTIONS
        )
        + ".",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=Path("docs/composite-height-study.md"))
    args = parser.parse_args(argv)
    grid = Grid()
    text = report(run(grid), grid)
    args.output.write_text(text, encoding="utf-8")
    print(f"composite height study: wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
