"""Synthetic log generator (PLAN.md, "Synthetic fixtures"; Stage 4).

Produces trajectories from analytic motion, with exact truth at any time:

- :func:`straight_line`: constant velocity along a straight line in ECEF.
- :func:`circular_orbit`: a circle of given radius in the horizontal plane
  of its centre (an exact circle in ECEF), at constant speed.
- :func:`coordinated_turn`: the same circle flown with the bank angle of a
  coordinated turn, tan(bank) = v^2 / (g R), g = 9.80665 m/s^2 (standard
  gravity, a defined constant).
- :func:`fixed_site`: a constant position and attitude.

:func:`write_log` writes a motion as a ``csv_generic`` log in the canonical
column layout, in any supported time base and format, at any rate.

The writer's time conversions do not use link-lyrebird: GPS - UTC is taken as 18 s,
the value design doc section 3.2 states and the IERS list gives from
2017-01-01, so the writer refuses instants outside 2017-01-01 to 2027-06-27.
Times are handled as integer nanoseconds and written as exact decimals.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from link_lyrebird.geometry.attitude import Attitude
from link_lyrebird.geometry.frames import ecef_to_geodetic, ecef_to_ned_matrix, geodetic_to_ecef

STANDARD_GRAVITY_M_S2 = 9.80665
GPS_MINUS_UTC_S = 18  # design doc 3.2; IERS leap-seconds.list from 2017-01-01
_VALID_FROM = datetime(2017, 1, 1, tzinfo=UTC)
_VALID_UNTIL = datetime(2027, 6, 28, tzinfo=UTC)
_GPS_EPOCH = datetime(1980, 1, 6, tzinfo=UTC)
NS = 1_000_000_000


@dataclass(frozen=True)
class Motion:
    """Analytic motion: position (ECEF) and attitude (body to NED) at any time."""

    name: str
    position: Callable[[np.ndarray], np.ndarray]
    """t (N,) seconds from the epoch -> ECEF (N, 3) metres."""
    ypr_deg: Callable[[np.ndarray], tuple[np.ndarray, np.ndarray, np.ndarray]] | None
    """t (N,) -> (yaw, pitch, roll) in degrees, or None for a log without attitude."""

    def attitude(self, t: np.ndarray) -> Attitude:
        assert self.ypr_deg is not None
        yaw, pitch, roll = self.ypr_deg(t)
        return Attitude.from_euler_ypr(np.radians(yaw), np.radians(pitch), np.radians(roll))


def _local_axes(lat_deg: float, lon_deg: float, height_m: float) -> tuple[np.ndarray, ...]:
    centre = geodetic_to_ecef(math.radians(lat_deg), math.radians(lon_deg), height_m)
    r = ecef_to_ned_matrix(math.radians(lat_deg), math.radians(lon_deg))
    return centre, r[0], r[1], r[2]  # centre, north, east, down (ECEF unit vectors)


def straight_line(
    lat_deg: float, lon_deg: float, height_m: float, velocity_ned_m_s: tuple[float, float, float]
) -> Motion:
    """Constant velocity from a start point; the velocity is given in the start's NED."""
    start, north, east, down = _local_axes(lat_deg, lon_deg, height_m)
    v = velocity_ned_m_s[0] * north + velocity_ned_m_s[1] * east + velocity_ned_m_s[2] * down
    heading = math.degrees(math.atan2(velocity_ned_m_s[1], velocity_ned_m_s[0]))

    def position(t: np.ndarray) -> np.ndarray:
        return start + np.asarray(t, dtype=float)[:, None] * v

    def ypr(t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        z = np.zeros_like(np.asarray(t, dtype=float))
        return z + heading, z, z

    return Motion("straight line", position, ypr)


def circular_orbit(
    lat_deg: float,
    lon_deg: float,
    height_m: float,
    radius_m: float,
    speed_m_s: float,
    bank_deg: float = 0.0,
) -> Motion:
    """A circle in the horizontal plane of its centre, clockwise seen from above.

    Position: c + R (cos(w t) north + sin(w t) east), w = v / R. The attitude
    heads along the circle (yaw = w t + 90 degrees from the centre's north) with
    a constant bank.
    """
    centre, north, east, _ = _local_axes(lat_deg, lon_deg, height_m)
    omega = speed_m_s / radius_m

    def position(t: np.ndarray) -> np.ndarray:
        a = omega * np.asarray(t, dtype=float)
        return centre + radius_m * (np.cos(a)[:, None] * north + np.sin(a)[:, None] * east)

    def ypr(t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        a = np.degrees(omega * np.asarray(t, dtype=float)) + 90.0
        yaw = np.mod(a + 180.0, 360.0) - 180.0
        return yaw, np.zeros_like(yaw), np.zeros_like(yaw) + bank_deg

    return Motion(f"circular orbit R={radius_m} m", position, ypr)


def coordinated_turn(
    lat_deg: float, lon_deg: float, height_m: float, radius_m: float, speed_m_s: float
) -> Motion:
    """A circular orbit flown with the coordinated-turn bank, tan(bank) = v^2 / (g R)."""
    bank = math.degrees(math.atan(speed_m_s**2 / (STANDARD_GRAVITY_M_S2 * radius_m)))
    motion = circular_orbit(lat_deg, lon_deg, height_m, radius_m, speed_m_s, bank)
    return Motion("coordinated turn", motion.position, motion.ypr_deg)


def fixed_site(
    lat_deg: float, lon_deg: float, height_m: float, ypr_deg: tuple[float, float, float]
) -> Motion:
    point = geodetic_to_ecef(math.radians(lat_deg), math.radians(lon_deg), height_m)

    def position(t: np.ndarray) -> np.ndarray:
        return np.tile(point, (np.asarray(t).size, 1))

    def ypr(t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        z = np.zeros(np.asarray(t).size)
        return z + ypr_deg[0], z + ypr_deg[1], z + ypr_deg[2]

    return Motion("fixed site", position, ypr)


def sample_times_ns(start_ns: int, interval_ns: int, count: int) -> np.ndarray:
    """Sample times as integer nanoseconds from the epoch: start + k x interval."""
    return start_ns + interval_ns * np.arange(count, dtype=np.int64)


def _decimal(ns: int) -> str:
    sign = "-" if ns < 0 else ""
    whole, frac = divmod(abs(int(ns)), NS)
    return f"{sign}{whole}.{frac:09d}"


def _check_range(epoch: datetime, offset_ns: int) -> datetime:
    instant = epoch + timedelta(microseconds=offset_ns // 1000)
    assert offset_ns % 1000 == 0, "the writer handles whole microseconds"
    assert _VALID_FROM <= instant < _VALID_UNTIL, f"{instant} outside the writer's GPS-UTC range"
    return instant


def write_log(
    path: Path,
    motion: Motion,
    epoch_utc: datetime,
    times_ns: np.ndarray,
    *,
    time_base: str = "GPS",
    time_format: str | None = None,
    boot_epoch_utc: datetime | None = None,
    with_attitude: bool = True,
) -> Path:
    """Write ``motion`` sampled at ``times_ns`` (nanoseconds from the epoch) as a CSV log.

    Columns follow the canonical layout of link_lyrebird.ingest.csv_generic, or for
    ``time_format="gps_week_seconds"`` the columns ``gps_week`` and
    ``gps_seconds_of_week``. Latitude, longitude and height are written with
    17 significant digits (exact float64 round trip).
    """
    t_s = times_ns.astype(np.float64) / NS
    lat, lon, h = ecef_to_geodetic(motion.position(t_s))
    attitude = motion.ypr_deg(t_s) if (with_attitude and motion.ypr_deg) else None
    epoch_offset_gps_ns = int((epoch_utc - _GPS_EPOCH).total_seconds()) * NS + GPS_MINUS_UTC_S * NS
    assert (epoch_utc - _GPS_EPOCH).microseconds == 0

    if time_base == "GPS":
        fmt = time_format or "seconds"
        header = (
            ["gps_week", "gps_seconds_of_week"] if fmt == "gps_week_seconds" else ["gps_time_s"]
        )
        if fmt == "iso8601":
            header = ["gps_label"]
    elif time_base == "UTC":
        fmt = time_format or "iso8601"
        header = ["utc_time"] if fmt == "iso8601" else ["unix_time_s"]
    else:
        fmt = "seconds"
        header = ["boot_time_s"]
        assert boot_epoch_utc is not None
    header += ["lat_deg", "lon_deg", "height_m"]
    if attitude is not None:
        header += ["yaw_deg", "pitch_deg", "roll_deg"]

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for i, offset_ns in enumerate(times_ns.tolist()):
            instant = _check_range(epoch_utc, offset_ns)
            if time_base == "GPS":
                gps_ns = epoch_offset_gps_ns + offset_ns
                if fmt == "gps_week_seconds":
                    week, sow = divmod(gps_ns, 604800 * NS)
                    time_cells = [str(week), _decimal(sow)]
                elif fmt == "iso8601":
                    label = _GPS_EPOCH + timedelta(microseconds=gps_ns // 1000)
                    time_cells = [label.strftime("%Y-%m-%dT%H:%M:%S.%f")]
                else:
                    time_cells = [_decimal(gps_ns)]
            elif time_base == "UTC":
                if fmt == "iso8601":
                    time_cells = [instant.strftime("%Y-%m-%dT%H:%M:%S.%fZ")]
                else:
                    unix = datetime(1970, 1, 1, tzinfo=UTC)
                    unix_ns = int((epoch_utc - unix).total_seconds()) * NS + offset_ns
                    time_cells = [_decimal(unix_ns)]
            else:
                assert boot_epoch_utc is not None
                boot_offset_ns = (
                    int((epoch_utc - boot_epoch_utc).total_seconds() * 1_000_000) * 1000
                )
                time_cells = [_decimal(boot_offset_ns + offset_ns)]
            row = [
                *time_cells,
                repr(math.degrees(lat[i])),
                repr(math.degrees(lon[i])),
                repr(float(h[i])),
            ]
            if attitude is not None:
                row += [
                    repr(float(attitude[0][i])),
                    repr(float(attitude[1][i])),
                    repr(float(attitude[2][i])),
                ]
            writer.writerow(row)
    return path
