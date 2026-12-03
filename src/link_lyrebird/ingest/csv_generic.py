"""The generic CSV log adapter (``adapter: csv_generic``; decision 0010).

File layout: UTF-8 text (a byte-order mark is allowed), comma-separated, one
header row naming the columns, then one row per sample. Columns not named in
the mapping are ignored. An empty cell, or ``nan`` in any case, is a missing
value; a missing time is an error, a missing position or attitude value is a
gap in that quantity.

Column mapping: the trajectory's ``columns`` block, or if it is omitted the
canonical layout below, whose column names carry their units and formats:

==========  ==========================================================
Quantity    Canonical column (unit or format)
==========  ==========================================================
time        ``gps_time_s`` for GPS (seconds since the GPS epoch),
            ``utc_time`` for UTC (ISO 8601), ``boot_time_s`` for boot
            (seconds since boot)
latitude    ``lat_deg`` (degrees)
longitude   ``lon_deg`` (degrees)
height      ``height_m`` (metres, in the declared height datum)
attitude    ``yaw_deg``, ``pitch_deg``, ``roll_deg`` (degrees), used if
            all three are in the header
==========  ==========================================================

Conversion: positions go through the declared CRS and height datum to WGS 84
ECEF (link_lyrebird.geometry.datum); a declared magnetic declination turns magnetic
heading into true heading (true = magnetic + declination, east positive);
yaw, pitch and roll become body-to-NED quaternions; times become GPS-scale
nanoseconds and then seconds from the scenario epoch, after adding any
declared clock offset. The raw file is read once, never written, and hashed.
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Mapping
from pathlib import Path

import numpy as np

from link_lyrebird.geometry.attitude import Attitude
from link_lyrebird.geometry.datum import DatumError, position_converter
from link_lyrebird.geometry.frames import geodetic_to_ecef
from link_lyrebird.ingest.trajectory import FloatArray, IngestError, IntArray, Trajectory, read_raw
from link_lyrebird.scenario.schema import AngleColumn, Columns, LengthColumn, TimeColumn
from link_lyrebird.scenario.schema import Measured as MeasuredConfig
from link_lyrebird.scenario.schema import Trajectory as TrajectoryConfig
from link_lyrebird.timeline.leapseconds import BUILT_IN, LeapSecondError, LeapSecondTable
from link_lyrebird.timeline.timebase import (
    TimeBase,
    TimeFormat,
    TimestampError,
    datetime_to_gps_ns,
    decimal_seconds_to_ns,
    internal_time_s,
    parse_log_times,
)
from link_lyrebird.units import Dimension, column_scale

NAME = "csv_generic"

_CANONICAL_TIME = {
    "GPS": TimeColumn(column="gps_time_s", format="seconds"),
    "UTC": TimeColumn(column="utc_time", format="iso8601"),
    "boot": TimeColumn(column="boot_time_s", format="seconds"),
}
_CANONICAL_ATTITUDE = ("yaw_deg", "pitch_deg", "roll_deg")


def canonical_columns(time_base: str, header: list[str], path: Path) -> Columns:
    """The column mapping used when a trajectory gives none (module docstring)."""
    present = [name for name in _CANONICAL_ATTITUDE if name in header]
    if present and len(present) != len(_CANONICAL_ATTITUDE):
        missing = sorted(set(_CANONICAL_ATTITUDE) - set(present))
        raise IngestError(
            f"{path}: the header has {', '.join(present)} but not {', '.join(missing)}: give all "
            "three attitude columns or none, or declare the columns"
        )
    yaw, pitch, roll = (
        (AngleColumn(column=name, unit="deg") for name in _CANONICAL_ATTITUDE)
        if present
        else (None, None, None)
    )
    return Columns(
        time=_CANONICAL_TIME[time_base],
        lat=AngleColumn(column="lat_deg", unit="deg"),
        lon=AngleColumn(column="lon_deg", unit="deg"),
        height=LengthColumn(column="height_m", unit="m"),
        yaw=yaw,
        pitch=pitch,
        roll=roll,
    )


def _read_table(data: bytes, path: Path) -> tuple[list[str], list[list[str]], list[int]]:
    try:
        data.decode("utf-8-sig")  # the whole file, so an error gives its position
    except UnicodeDecodeError as exc:
        raise IngestError(f"{path}: not UTF-8 text (byte {exc.start})") from exc
    # Decoded again piece by piece: StringIO would hold four bytes per character.
    reader = csv.reader(io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig", newline=""))
    try:
        header = next(reader)
    except StopIteration:
        raise IngestError(f"{path}: the file is empty (expected a header row)") from None
    header = [name.strip() for name in header]
    if len(set(header)) != len(header):
        raise IngestError(f"{path}: line 1: duplicate column names in the header")
    rows: list[list[str]] = []
    lines: list[int] = []
    for row in reader:
        if not row or all(not cell.strip() for cell in row):
            continue
        if len(row) != len(header):
            raise IngestError(
                f"{path}: line {reader.line_num}: {len(row)} fields, but the header has "
                f"{len(header)}"
            )
        rows.append(row)
        lines.append(reader.line_num)
    if not rows:
        raise IngestError(f"{path}: no data rows after the header")
    return header, rows, lines


def _column(header: list[str], rows: list[list[str]], name: str, path: Path) -> list[str]:
    if name not in header:
        raise IngestError(f"{path}: no column {name!r} (header: {', '.join(header)})")
    index = header.index(name)
    return [row[index] for row in rows]


def _numbers(values: list[str], name: str, path: Path, lines: list[int]) -> FloatArray:
    # Fast path: every cell is a finite number. float() ignores surrounding white space, so it
    # gives the same values as the loop below, which handles missing cells and names errors.
    try:
        plain = np.fromiter(map(float, values), dtype=np.float64, count=len(values))
    except ValueError:
        pass
    else:
        if np.isfinite(plain).all():
            return plain
    out = np.empty(len(values), dtype=np.float64)
    for i, text in enumerate(values):
        cell = text.strip()
        if not cell or cell.lower() == "nan":
            out[i] = np.nan
            continue
        try:
            value = float(cell)
        except ValueError:
            raise IngestError(
                f"{path}: line {lines[i]}: column {name!r}: not a number: {cell!r}"
            ) from None
        if not math.isfinite(value):
            raise IngestError(f"{path}: line {lines[i]}: column {name!r}: not finite: {cell!r}")
        out[i] = value
    return out


def _quantity(
    header: list[str],
    rows: list[list[str]],
    lines: list[int],
    spec: AngleColumn | LengthColumn,
    dimension: Dimension,
    path: Path,
) -> FloatArray:
    raw = _numbers(_column(header, rows, spec.column, path), spec.column, path, lines)
    return raw * column_scale(spec.unit, dimension)


def read_time_column(
    header: list[str],
    rows: list[list[str]],
    lines: list[int],
    column: TimeColumn,
    config: TrajectoryConfig | MeasuredConfig,
    path: Path,
    leap_seconds: LeapSecondTable,
) -> IntArray:
    """GPS nanoseconds of every row: strictly increasing, with the clock offset added."""
    times = _column(header, rows, column.column, path)
    for i, text in enumerate(times):
        if not text.strip():
            raise IngestError(f"{path}: line {lines[i]}: the time is missing")
    weeks = _column(header, rows, column.week_column, path) if column.week_column else None
    offset_ns = 0
    if config.clock_offset_s is not None:
        offset_ns = decimal_seconds_to_ns(repr(config.clock_offset_s))
    try:
        boot_ns = (
            datetime_to_gps_ns(config.boot_epoch_utc, leap_seconds)
            if config.boot_epoch_utc
            else None
        )
        gps_ns = parse_log_times(
            times,
            TimeBase(config.time_base),
            TimeFormat(column.format),
            weeks=weeks,
            boot_epoch_gps_ns=boot_ns,
            clock_offset_ns=offset_ns,
            leap_seconds=leap_seconds,
        )
    except (TimestampError, LeapSecondError) as exc:
        message = str(exc)
        if message.startswith("row "):
            row_text, _, rest = message.partition(": ")
            message = f"line {lines[int(row_text[4:])]}: {rest}"
        raise IngestError(f"{path}: column {column.column!r}: {message}") from exc
    steps = np.diff(gps_ns)
    if np.any(steps <= 0):
        bad = int(np.flatnonzero(steps <= 0)[0])
        raise IngestError(
            f"{path}: line {lines[bad + 1]}: time does not increase "
            f"(line {lines[bad]} has the same or a later time)"
        )
    return gps_ns


def read_csv_trajectory(
    config: TrajectoryConfig,
    *,
    platform_id: str,
    epoch_gps_ns: int,
    geoid_grids: Mapping[str, Path],
    leap_seconds: LeapSecondTable = BUILT_IN,
) -> Trajectory:
    """Read a generic CSV log into a :class:`Trajectory` (see the module docstring)."""
    path = config.path
    data, source = read_raw(path)
    header, rows, lines = _read_table(data, path)
    columns = config.columns or canonical_columns(config.time_base, header, path)

    gps_ns = read_time_column(header, rows, lines, columns.time, config, path, leap_seconds)

    lat = _quantity(header, rows, lines, columns.lat, Dimension.ANGLE, path)
    lon = _quantity(header, rows, lines, columns.lon, Dimension.ANGLE, path)
    height = _quantity(header, rows, lines, columns.height, Dimension.LENGTH, path)
    try:
        converter = position_converter(config.crs, config.height_datum, geoid_grids)
    except DatumError as exc:
        raise IngestError(f"{path}: {exc}") from exc
    ecef = np.full((len(rows), 3), np.nan)
    has_position = ~(np.isnan(lat) | np.isnan(lon) | np.isnan(height))
    if np.any(has_position):
        try:
            lat_w, lon_w, h_w = converter.convert(
                lat[has_position], lon[has_position], height[has_position]
            )
        except DatumError as exc:
            raise IngestError(f"{path}: {exc}") from exc
        ecef[has_position] = geodetic_to_ecef(lat_w, lon_w, h_w)

    attitude = _attitude(header, rows, lines, columns, config, path)
    provenance: dict[str, object] = {
        "adapter": NAME,
        "time_base": config.time_base,
        "time_format": columns.time.format,
        "time_column": columns.time.column,
        "clock_offset_s": config.clock_offset_s,
        "boot_epoch_utc": config.boot_epoch_utc.isoformat() if config.boot_epoch_utc else None,
        "position": converter.describe(),
        "magnetic_declination_rad": config.magnetic_declination_rad,
        "reference_point": config.reference_point,
        "columns_declared": config.columns is not None,
        "leap_seconds": leap_seconds.describe(),
        # True if a UTC conversion in this log relied on the opt-in assumption
        # that no leap second was added after the table's expiry (decision 0010).
        "leap_second_assumption_used": bool(
            config.time_base != "GPS"
            and gps_ns.size
            and leap_seconds.assumed_after(int(gps_ns.max()))
        ),
        "rows": len(rows),
    }
    return Trajectory(
        platform_id=platform_id,
        time_s=internal_time_s(gps_ns, epoch_gps_ns),
        gps_ns=gps_ns,
        ecef_m=ecef,
        attitude_xyzw=attitude,
        source=source,
        provenance=provenance,
    )


def _attitude(
    header: list[str],
    rows: list[list[str]],
    lines: list[int],
    columns: Columns,
    config: TrajectoryConfig,
    path: Path,
) -> FloatArray | None:
    n = len(rows)
    if columns.yaw is not None and columns.pitch is not None and columns.roll is not None:
        yaw = _quantity(header, rows, lines, columns.yaw, Dimension.ANGLE, path)
        pitch = _quantity(header, rows, lines, columns.pitch, Dimension.ANGLE, path)
        roll = _quantity(header, rows, lines, columns.roll, Dimension.ANGLE, path)
        if config.magnetic_declination_rad is not None:
            yaw = yaw + config.magnetic_declination_rad
        ok = ~(np.isnan(yaw) | np.isnan(pitch) | np.isnan(roll))
        out = np.full((n, 4), np.nan)
        if np.any(ok):
            out[ok] = Attitude.from_euler_ypr(yaw[ok], pitch[ok], roll[ok]).quaternion_xyzw()
        return out
    if columns.qx is not None and columns.qy is not None and columns.qz is not None:
        assert columns.qw is not None
        parts = [
            _numbers(_column(header, rows, name, path), name, path, lines)
            for name in (columns.qx, columns.qy, columns.qz, columns.qw)
        ]
        quats = np.stack(parts, axis=-1)
        norm = np.linalg.norm(quats, axis=-1)
        ok = ~np.any(np.isnan(quats), axis=-1)
        zero = ok & (norm == 0.0)
        if np.any(zero):
            raise IngestError(
                f"{path}: line {lines[int(np.flatnonzero(zero)[0])]}: zero quaternion"
            )
        out = np.full((n, 4), np.nan)
        if np.any(ok):
            out[ok] = Attitude.from_quaternion_xyzw(quats[ok]).quaternion_xyzw()
        return out
    if config.magnetic_declination_rad is not None:
        raise IngestError(f"{path}: a magnetic declination is declared but the log has no yaw")
    return None
