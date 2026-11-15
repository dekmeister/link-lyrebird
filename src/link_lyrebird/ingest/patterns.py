"""Antenna pattern files and parametric pattern specifications (design doc 5.2, 5.3).

Every pattern file format is converted at import to one internal grid,
:class:`link_lyrebird.antenna.pattern.PatternGrid` (design doc 5). Two formats are
read, both link-lyrebird's own CSV layouts, so that every angle convention is stated
in the format rather than guessed from a third-party file (decision 0012).

Common layout: UTF-8 text (a byte-order mark is allowed). It opens with
comment lines ``# key: value``. The first must be ``# lyrebird-pattern: <kind> 1``,
naming the format and its version. The others are all required:

- ``frequency``: the frequency the pattern is for, with a unit (``1.35 GHz``);
- ``band``: the declared band around it, ``<low> to <high>`` with units;
  lookups at frequencies outside it are flagged (design doc 5.2);
- ``quantity``: ``directivity``, ``gain`` or ``realised_gain``;
- ``provenance``: ``datasheet``, ``measured_isolated`` or ``installed``.

A comma-separated table with a header row follows. Unknown keys and columns,
missing or non-finite values and duplicate rows are errors that name the file
and line. The file is opened read-only, read once and hashed.

``grid-3d`` (a full 3D grid; design doc 5.3, first row). Columns
``theta_deg, phi_deg, gain_dbi``: theta is the polar angle from the
antenna's +z axis (0 to 180), phi is measured from +x toward +y (0 to
below 360; rows at phi = 360 are accepted if they repeat phi = 0). These are
the antenna-frame angles of design doc 5.1 (IEEE Std 149 spherical
coordinates). The rows, in any order, must fill a regular grid.

``two-cut`` (two principal cuts; design doc 5.3, second row). Columns
``cut, angle_deg, gain_dbi``, with ``cut`` one of:

- ``horizontal``: the cut in the antenna's x-y plane (theta = 90 deg);
  ``angle_deg`` is phi, regular over [0, 360);
- ``vertical``: the cut in the x-z plane; ``angle_deg`` is psi, the angle from
  +z toward +x, regular over [0, 360). psi in [0, 180] is (theta = psi,
  phi = 0); psi in (180, 360) is (theta = 360 - psi, phi = 180).

Both steps must divide 180 degrees. The cuts meet at (theta 90, phi 0) and
(theta 90, phi 180) and must agree there within CUT_AGREEMENT_DB.

The 3D pattern is reconstructed by the method named
``lyrebird-two-cut-blend-1`` (decision 0012, proposed; the method is an open
question in PLAN.md), and the pattern is flagged as an approximation. With
H(phi) the horizontal cut, V_f(theta) = V(psi = theta) the front half of the
vertical cut and V_b(theta) = V(psi = 360 - theta) its back half:

    w(phi)         = cos^2(phi / 2)                  (1 at phi = 0, 0 at phi = 180)
    V(theta, phi)  = w V_f(theta) + (1 - w) V_b(theta)
    G(theta, phi)  = V(theta, phi) + sin^2(theta) [H(phi) - V(90 deg, phi)]

all in dB. By construction G equals H on the horizontal plane, V_f and V_b
on the vertical plane (when the cuts agree where they meet), and has one value
at each pole. Away from the principal planes it is an interpolation with no
physical basis, least accurate midway between them (design doc 5.3).
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Callable
from pathlib import Path

import numpy as np

from link_lyrebird.antenna.parametric import HalfWaveDipole, Isotropic
from link_lyrebird.antenna.pattern import (
    Band,
    FloatArray,
    GainPattern,
    GainQuantity,
    PatternError,
    PatternGrid,
    PatternInfo,
    Provenance,
)
from link_lyrebird.ingest.trajectory import IngestError, RawSource, read_raw
from link_lyrebird.scenario.schema import (
    ParametricF1336Omni,
    ParametricHalfWaveDipole,
    ParametricIsotropic,
)
from link_lyrebird.units import Dimension, UnitError, parse_quantity

GRID_3D = "grid-3d"
TWO_CUT = "two-cut"
FORMAT_VERSION = "1"
TWO_CUT_METHOD = "lyrebird-two-cut-blend-1"

# The two cuts of a two-cut file meet at two points; their values there must
# agree within this, or the reconstruction would not reproduce both cuts
# (decision 0012).
CUT_AGREEMENT_DB = 0.1

# Angles in a file are compared with the regular grid to this tolerance: far
# finer than any angle a pattern file states, coarse enough for decimal text.
_ANGLE_TOLERANCE_DEG = 1e-6

_REQUIRED_KEYS = ("frequency", "band", "quantity", "provenance")
_FILE_PROVENANCE = {
    p.value: p for p in (Provenance.DATASHEET, Provenance.MEASURED_ISOLATED, Provenance.INSTALLED)
}


def _fail(path: Path, message: str, line: int | None = None) -> PatternError:
    where = f"{path}: line {line}: " if line is not None else f"{path}: "
    return PatternError(where + message)


def _split_header(text: str, path: Path) -> tuple[str, dict[str, tuple[str, int]], str, int]:
    """Split a pattern file into its kind, metadata and the table text."""
    lines = text.splitlines(keepends=True)
    if not lines or not lines[0].startswith("#"):
        raise _fail(path, "a pattern file starts with '# lyrebird-pattern: <kind> 1'", 1)
    meta: dict[str, tuple[str, int]] = {}
    index = 0
    for index, raw in enumerate(lines):
        if not raw.startswith("#"):
            break
        body = raw[1:].strip()
        if not body:
            continue
        key, sep, value = body.partition(":")
        if not sep:
            raise _fail(path, f"expected '# key: value', got {raw.strip()!r}", index + 1)
        key = key.strip()
        if key in meta:
            raise _fail(path, f"duplicate key {key!r}", index + 1)
        meta[key] = (value.strip(), index + 1)
    else:
        index = len(lines)
    signature = meta.pop("lyrebird-pattern", None)
    if signature is None or signature[1] != 1:
        raise _fail(path, "the first line must be '# lyrebird-pattern: <kind> 1'", 1)
    parts = signature[0].split()
    if len(parts) != 2 or parts[0] not in (GRID_3D, TWO_CUT):
        raise _fail(
            path, f"unknown pattern format {signature[0]!r} (expected {GRID_3D} or {TWO_CUT})", 1
        )
    if parts[1] != FORMAT_VERSION:
        raise _fail(
            path, f"unsupported {parts[0]} version {parts[1]!r} (expected {FORMAT_VERSION})", 1
        )
    return parts[0], meta, "".join(lines[index:]), index


def _info(
    meta: dict[str, tuple[str, int]], path: Path, source: RawSource, approximation: str | None
) -> PatternInfo:
    unknown = sorted(set(meta) - set(_REQUIRED_KEYS))
    if unknown:
        raise _fail(
            path,
            f"unknown key {unknown[0]!r} (allowed: {', '.join(_REQUIRED_KEYS)})",
            meta[unknown[0]][1],
        )
    missing = [key for key in _REQUIRED_KEYS if key not in meta]
    if missing:
        raise _fail(path, f"missing required key {missing[0]!r} (there is no default)")

    def frequency(text: str, line: int) -> float:
        try:
            return parse_quantity(text, Dimension.FREQUENCY)
        except UnitError as exc:
            raise _fail(path, f"{exc}", line) from None

    freq_text, freq_line = meta["frequency"]
    frequency_hz = frequency(freq_text, freq_line)
    band_text, band_line = meta["band"]
    low, sep, high = band_text.partition(" to ")
    if not sep:
        raise _fail(path, f"band must be '<low> to <high>', got {band_text!r}", band_line)
    try:
        band = Band(frequency(low.strip(), band_line), frequency(high.strip(), band_line))
    except PatternError as exc:
        raise _fail(path, str(exc), band_line) from None
    quantity_text, quantity_line = meta["quantity"]
    try:
        quantity = GainQuantity(quantity_text)
    except ValueError:
        allowed = ", ".join(q.value for q in GainQuantity)
        raise _fail(
            path, f"quantity must be one of {allowed}, got {quantity_text!r}", quantity_line
        ) from None
    provenance_text, provenance_line = meta["provenance"]
    if provenance_text not in _FILE_PROVENANCE:
        allowed = ", ".join(_FILE_PROVENANCE)
        raise _fail(
            path, f"provenance must be one of {allowed}, got {provenance_text!r}", provenance_line
        )
    try:
        return PatternInfo(
            name=str(path),
            quantity=quantity,
            provenance=_FILE_PROVENANCE[provenance_text],
            frequency_hz=frequency_hz,
            band=band,
            approximation=approximation,
            sha256=source.sha256,
        )
    except PatternError as exc:
        raise _fail(path, str(exc).removeprefix(f"{path}: "), band_line) from None


def _table(
    text: str, first_line: int, path: Path, columns: tuple[str, ...]
) -> tuple[list[list[str]], list[int]]:
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = [name.strip() for name in next(reader)]
    except StopIteration:
        raise _fail(
            path, f"no table after the header comments (expected columns {', '.join(columns)})"
        ) from None
    if tuple(header) != columns:
        raise _fail(
            path,
            f"the table columns must be {', '.join(columns)}, got {', '.join(header)}",
            first_line + 1,
        )
    rows: list[list[str]] = []
    lines: list[int] = []
    for row in reader:
        line = first_line + reader.line_num
        if not row or all(not cell.strip() for cell in row):
            continue
        if len(row) != len(columns):
            raise _fail(path, f"{len(row)} fields, expected {len(columns)}", line)
        rows.append([cell.strip() for cell in row])
        lines.append(line)
    if not rows:
        raise _fail(path, "no data rows in the table")
    return rows, lines


def _number(text: str, column: str, path: Path, line: int) -> float:
    try:
        value = float(text)
    except ValueError:
        raise _fail(path, f"column {column!r}: not a number: {text!r}", line) from None
    if not math.isfinite(value):
        raise _fail(
            path, f"column {column!r}: not finite: {text!r} (missing values are not allowed)", line
        )
    return value


def _axis_index(
    value_deg: float, step_deg: float, count: int, what: str, path: Path, line: int
) -> int:
    position = value_deg / step_deg
    index = round(position)
    if abs(position - index) * step_deg > _ANGLE_TOLERANCE_DEG or not 0 <= index < count:
        raise _fail(path, f"{what} = {value_deg:g} deg is not on the regular grid", line)
    return index


def _step(values: list[float], span_deg: float, what: str, path: Path) -> float:
    distinct = sorted(set(values))
    if len(distinct) < 2:
        raise _fail(path, f"the {what} axis needs at least two values")
    step = distinct[1] - distinct[0]
    count = span_deg / step
    if abs(count - round(count)) * step > _ANGLE_TOLERANCE_DEG:
        raise _fail(path, f"the {what} step {step:g} deg does not divide {span_deg:g} deg")
    return span_deg / round(count)


def _read_grid_3d(text: str, first_line: int, path: Path, info: PatternInfo) -> PatternGrid:
    rows, lines = _table(text, first_line, path, ("theta_deg", "phi_deg", "gain_dbi"))
    theta = [_number(r[0], "theta_deg", path, n) for r, n in zip(rows, lines, strict=True)]
    phi = [_number(r[1], "phi_deg", path, n) for r, n in zip(rows, lines, strict=True)]
    gain = [_number(r[2], "gain_dbi", path, n) for r, n in zip(rows, lines, strict=True)]
    for value, line in zip(theta, lines, strict=True):
        if not 0.0 <= value <= 180.0:
            raise _fail(path, f"theta_deg = {value:g} is outside [0, 180]", line)
    for value, line in zip(phi, lines, strict=True):
        if not 0.0 <= value <= 360.0:
            raise _fail(path, f"phi_deg = {value:g} is outside [0, 360]", line)
    theta_step = _step(theta, 180.0, "theta", path)
    phi_step = _step([p for p in phi if p < 360.0 - _ANGLE_TOLERANCE_DEG], 360.0, "phi", path)
    m = round(180.0 / theta_step) + 1
    n = round(360.0 / phi_step)
    grid = np.full((m, n), np.nan)
    wrap: list[tuple[int, float, int]] = []
    for t, p, g, line in zip(theta, phi, gain, lines, strict=True):
        i = _axis_index(t, theta_step, m, "theta", path, line)
        if abs(p - 360.0) <= _ANGLE_TOLERANCE_DEG:
            wrap.append((i, g, line))
            continue
        j = _axis_index(p, phi_step, n, "phi", path, line)
        if not math.isnan(grid[i, j]):
            raise _fail(path, f"duplicate row for theta {t:g} deg, phi {p:g} deg", line)
        grid[i, j] = g
    missing = np.argwhere(np.isnan(grid))
    if missing.size:
        i, j = missing[0]
        raise _fail(
            path,
            f"the grid has no value at theta {i * theta_step:g} deg, phi {j * phi_step:g} deg "
            f"({len(missing)} grid points missing)",
        )
    for i, g, line in wrap:
        if abs(g - grid[i, 0]) > 1e-9:
            raise _fail(path, "a row at phi = 360 deg must repeat the value at phi = 0 deg", line)
    try:
        return PatternGrid(
            info,
            np.radians(np.arange(m) * theta_step),
            np.radians(np.arange(n) * phi_step),
            grid,
        )
    except PatternError as exc:
        raise _fail(path, str(exc).removeprefix(f"{path}: ")) from None


def _cut(rows: list[tuple[float, float, int]], what: str, path: Path) -> tuple[float, FloatArray]:
    if not rows:
        raise _fail(path, f"no rows for the {what} cut")
    angles = [a for a, _, _ in rows]
    for angle, _, line in rows:
        if not 0.0 <= angle < 360.0:
            raise _fail(path, f"{what} angle_deg = {angle:g} is outside [0, 360)", line)
    step = _step(angles, 360.0, what, path)
    count = round(360.0 / step)
    values = np.full(count, np.nan)
    for angle, gain, line in rows:
        j = _axis_index(angle, step, count, f"{what} angle", path, line)
        if not math.isnan(values[j]):
            raise _fail(path, f"duplicate {what} row at {angle:g} deg", line)
        values[j] = gain
    missing = np.flatnonzero(np.isnan(values))
    if missing.size:
        raise _fail(path, f"the {what} cut has no value at {missing[0] * step:g} deg")
    return step, values


def reconstruct_two_cut(
    horizontal_dbi: FloatArray, vertical_dbi: FloatArray
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Reconstruct a full grid from two cuts by ``lyrebird-two-cut-blend-1``.

    ``horizontal_dbi`` (N,) is H at phi = j * 360 / N; ``vertical_dbi`` (K,)
    is V at psi = k * 360 / K. N must be even, so that phi = 180 deg is a
    sample, and K a multiple of 4, so that theta = 90 deg is one. Returns
    (theta_rad, phi_rad, gain_dbi) for the grid with K/2 + 1 theta rows and
    N phi columns. The formula is in the module docstring.
    """
    n = horizontal_dbi.size
    k = vertical_dbi.size
    if n % 2 or k % 4:
        raise PatternError(
            "the horizontal step must divide 180 deg and the vertical step 90 deg, so that "
            "phi = 180 deg and theta = 90 deg are samples"
        )
    m = k // 2 + 1
    rows = np.arange(m)
    theta = np.pi * rows / (m - 1)
    phi = 2.0 * math.pi * np.arange(n) / n
    front = vertical_dbi[rows]  # psi = theta (phi = 0 half)
    back = vertical_dbi[(k - rows) % k]  # psi = 360 deg - theta (phi = 180 half)
    w = np.cos(phi / 2.0) ** 2
    blended = w[None, :] * front[:, None] + (1.0 - w[None, :]) * back[:, None]
    horizon = (m - 1) // 2
    sin2 = np.sin(theta) ** 2
    sin2[[0, -1]] = 0.0  # exactly zero at the poles, so each pole has one value
    gain = blended + sin2[:, None] * (horizontal_dbi - blended[horizon])[None, :]
    return theta, phi, gain


def _read_two_cut(text: str, first_line: int, path: Path, info: PatternInfo) -> PatternGrid:
    rows, lines = _table(text, first_line, path, ("cut", "angle_deg", "gain_dbi"))
    cuts: dict[str, list[tuple[float, float, int]]] = {"horizontal": [], "vertical": []}
    for row, line in zip(rows, lines, strict=True):
        if row[0] not in cuts:
            raise _fail(path, f"cut must be 'horizontal' or 'vertical', got {row[0]!r}", line)
        cuts[row[0]].append(
            (
                _number(row[1], "angle_deg", path, line),
                _number(row[2], "gain_dbi", path, line),
                line,
            )
        )
    h_step, horizontal = _cut(cuts["horizontal"], "horizontal", path)
    v_step, vertical = _cut(cuts["vertical"], "vertical", path)
    if vertical.size % 4:
        raise _fail(path, f"the vertical step {v_step:g} deg must divide 90 deg")
    if horizontal.size % 2:
        raise _fail(path, f"the horizontal step {h_step:g} deg must divide 180 deg")
    # The cuts meet at (theta 90, phi 0) = psi 90 and (theta 90, phi 180) = psi 270.
    meet = (
        (horizontal[0], vertical[vertical.size // 4], "theta 90 deg, phi 0 deg"),
        (
            horizontal[horizontal.size // 2],
            vertical[3 * vertical.size // 4],
            "theta 90 deg, phi 180 deg",
        ),
    )
    for h_value, v_value, where in meet:
        if abs(h_value - v_value) > CUT_AGREEMENT_DB:
            raise _fail(
                path,
                f"the cuts disagree where they meet ({where}): horizontal {h_value:g} dBi, "
                f"vertical {v_value:g} dBi (allowed {CUT_AGREEMENT_DB} dB, decision 0012)",
            )
    theta, phi, gain = reconstruct_two_cut(horizontal, vertical)
    try:
        return PatternGrid(info, theta, phi, gain)
    except PatternError as exc:
        raise _fail(path, str(exc).removeprefix(f"{path}: ")) from None


def read_pattern_file(path: Path) -> PatternGrid:
    """Read a pattern file (``grid-3d`` or ``two-cut``) into the internal grid."""
    try:
        data, source = read_raw(path)
    except IngestError as exc:
        raise PatternError(str(exc)) from None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _fail(path, f"not UTF-8 text (byte {exc.start})") from None
    kind, meta, table, first_line = _split_header(text, path)
    readers: dict[str, tuple[Callable[[str, int, Path, PatternInfo], PatternGrid], str | None]] = {
        GRID_3D: (_read_grid_3d, None),
        TWO_CUT: (_read_two_cut, TWO_CUT_METHOD),
    }
    reader, approximation = readers[kind]
    return reader(table, first_line, path, _info(meta, path, source, approximation))


def load_pattern(
    spec: Path | ParametricIsotropic | ParametricHalfWaveDipole | ParametricF1336Omni,
) -> GainPattern:
    """The pattern a scenario's ``pattern`` key names: a file or a parametric pattern."""
    if isinstance(spec, Path):
        return read_pattern_file(spec)
    if isinstance(spec, ParametricIsotropic):
        return Isotropic()
    if isinstance(spec, ParametricHalfWaveDipole):
        return HalfWaveDipole()
    raise PatternError(
        f"parametric pattern {spec.parametric!r} is not implemented yet: it needs the text of "
        "its ITU-R Recommendation (PLAN.md Stage 5)"
    )
