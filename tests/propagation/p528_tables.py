"""Reading the ITU-R P.528-5 validation data tables (supplement ZIP).

Source: ITU-R, R-REC-P.528-5-202109-I!!ZIP-E.zip, folder "Data Tables": 50
CSV files, one per frequency (100 to 30 000 MHz) and time percentage
(1, 5, 10, 50, 95 %), named like "1,200 MHz - Lb(0.50)_P528.csv". Layout:
a title row; a row of h2 (m) and a row of h1 (m) for each column; a header
row "D (km),FSL"; then one row per distance with the free-space loss and the
basic transmission loss Lb in dB for each (h1, h2) column, printed to 0.1 dB.
The supplement's readme says the tables were generated with the integral
software built with Visual Studio 2019. The polarisation is not stated; the
tables match T_pol = 0 (horizontal) to the printed precision and differ
from vertical by up to 2.6 dB at 100 MHz, so they are horizontal.

The ZIP is read in place (never extracted) from reference_data/.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from rflink.propagation.p528 import call_p528

ZIP_NAME = "itu/R-REC-P.528-5-202109-I!!ZIP-E.zip"
ZIP_SOURCE = (
    "ITU-R Recommendation P.528-5 supplement R-REC-P.528-5-202109-I!!ZIP-E.zip, "
    "https://www.itu.int/rec/R-REC-P.528/en"
)
TABLE_POLARISATION = 0  # horizontal; see the module docstring
# The tables print Lb to 0.1 dB: a correct value lies within 0.05 dB of the
# printed one; 1e-9 dB more covers the rounding of the comparison itself.
TABLE_TOLERANCE_DB = 0.05 + 1e-9
_NAME = re.compile(r"^Data Tables/([\d,]+) MHz - Lb\(([\d.]+)\)_P528\.csv$")


@dataclass(frozen=True)
class Table:
    name: str
    f_mhz: float
    p_percent: float
    h1_m: tuple[float, ...]
    h2_m: tuple[float, ...]
    rows: tuple[tuple[float, tuple[float, ...]], ...]
    """(distance km, Lb per column)."""


def read_tables(zip_path: Path) -> list[Table]:
    tables: list[Table] = []
    with zipfile.ZipFile(zip_path) as archive:
        for name in sorted(archive.namelist()):
            match = _NAME.match(name)
            if match is None:
                continue
            f_mhz = float(match[1].replace(",", ""))
            p = float(match[2]) * 100.0
            lines = list(csv.reader(io.StringIO(archive.read(name).decode("utf-8-sig"))))
            assert (
                lines[1][1] == "h2(m)"
                and lines[2][1] == "h1(m)"
                and lines[3][:2]
                == [
                    "D (km)",
                    "FSL",
                ]
            ), name
            h2 = tuple(float(v) for v in lines[1][2:])
            h1 = tuple(float(v) for v in lines[2][2:])
            rows = tuple(
                (float(r[0]), tuple(float(v) for v in r[2 : 2 + len(h1)]))
                for r in lines[4:]
                if r and r[0].strip()
            )
            tables.append(Table(name, f_mhz, p, h1, h2, rows))
    return tables


def check_rows(args: tuple[Table, tuple[float, ...] | None]) -> tuple[str, int, float, list[str]]:
    """Compare one table at the given distances (all if None); runs in a worker."""
    table, distances = args
    worst = 0.0
    count = 0
    failures: list[str] = []
    for d_km, values in table.rows:
        if distances is not None and d_km not in distances:
            continue
        for h1, h2, expected in zip(table.h1_m, table.h2_m, values, strict=True):
            raw = call_p528(d_km, h1, h2, table.f_mhz, TABLE_POLARISATION, table.p_percent)
            count += 1
            if h1 == h2 and d_km == 0:
                # Coincident terminals: the table prints 0 and the code returns 0 dB.
                if raw.a_db != expected:
                    failures.append(f"{table.name}: d=0 h={h1}: {raw.a_db} != {expected}")
                continue
            diff = abs(raw.a_db - expected)
            worst = max(worst, diff)
            if not diff <= TABLE_TOLERANCE_DB:
                failures.append(
                    f"{table.name}: d={d_km} km h1={h1} m h2={h2} m: {raw.a_db:.4f} vs {expected}"
                )
    return table.name, count, worst, failures
