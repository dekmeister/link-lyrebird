"""The generic CSV log adapter (Stage 4; design doc sections 3.2, 4.4, 11.2).

Logs are written by the synthetic generator (tests/synthetic/logs.py), whose
truth is analytic, or by hand where the case is about the file format.
"""

import hashlib
import math
import os
import stat
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import australia_linear_grid, linear_undulation
from synthetic.logs import (
    circular_orbit,
    coordinated_turn,
    fixed_site,
    sample_times_ns,
    straight_line,
    write_log,
)

from link_lyrebird.geometry.attitude import Attitude
from link_lyrebird.geometry.frames import ecef_to_geodetic, geodetic_to_ecef
from link_lyrebird.ingest import IngestError, ingest_platform, ingest_trajectory
from link_lyrebird.scenario import load_scenario_text
from link_lyrebird.scenario.schema import Trajectory as TrajectoryConfig
from link_lyrebird.timeline.timebase import datetime_to_gps_ns

EPOCH = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
EPOCH_NS = datetime_to_gps_ns(EPOCH)
NS = 1_000_000_000


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "flight logs ünï"
    path.mkdir()
    return path


def config(path: Path, **fields: object) -> TrajectoryConfig:
    """A trajectory block as the scenario loader would produce it."""
    data: dict[str, object] = {
        "adapter": "csv_generic",
        "path": path.name,
        "time_base": "GPS",
        "height_datum": "WGS84_ellipsoid",
        "reference_point": "imu",
    }
    data.update(fields)
    return TrajectoryConfig.model_validate(data, context={"base_dir": path.parent})


def ingest(cfg: TrajectoryConfig, grids: dict[str, Path] | None = None):  # type: ignore[no-untyped-def]
    return ingest_trajectory(
        cfg, platform_id="uav1", epoch_gps_ns=EPOCH_NS, geoid_grids=grids or {}
    )


@pytest.mark.unit
@pytest.mark.req("CONV-2-06")
@pytest.mark.req("CONV-11.2-01")
def test_raw_file_is_untouched_and_hashed(folder: Path) -> None:
    path = write_log(
        folder / "orbit.csv",
        circular_orbit(-30.0, 140.0, 1000.0, 800.0, 60.0),
        EPOCH,
        sample_times_ns(0, 10_000_000, 500),
    )
    before = path.read_bytes()
    mtime = path.stat().st_mtime_ns
    # Read-only on disk, as a user's archived log might be.
    path.chmod(stat.S_IRUSR | stat.S_IRGRP)
    try:
        trajectory = ingest(config(path))
    finally:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert path.read_bytes() == before
    assert path.stat().st_mtime_ns == mtime
    # The recorded hash is SHA-256 of the file's bytes, computed independently here.
    assert trajectory.source.sha256 == hashlib.sha256(before).hexdigest()
    assert trajectory.source.size_bytes == len(before)
    assert trajectory.source.path == path.resolve()


@pytest.mark.construct
@pytest.mark.req("CONV-11.2-01")
@pytest.mark.parametrize(
    ("motion", "base", "fmt"),
    [
        (circular_orbit(-30.0, 140.0, 1000.0, 800.0, 60.0), "GPS", "seconds"),
        (coordinated_turn(51.0, -1.0, 2500.0, 1500.0, 90.0), "GPS", "gps_week_seconds"),
        (straight_line(10.0, 20.0, 500.0, (80.0, -30.0, 2.0)), "GPS", "iso8601"),
        (fixed_site(-35.0, 149.0, 600.0, (12.0, 0.5, -0.3)), "UTC", "iso8601"),
        (circular_orbit(0.0, 179.99, 300.0, 400.0, 40.0), "UTC", "seconds"),
    ],
)
def test_synthetic_logs_ingest_to_their_truth(
    folder: Path, motion: object, base: str, fmt: str
) -> None:
    times_ns = sample_times_ns(-2 * NS, 20_000_000, 400)
    path = write_log(folder / "log.csv", motion, EPOCH, times_ns, time_base=base, time_format=fmt)  # type: ignore[arg-type]
    if fmt == "gps_week_seconds":
        columns = {
            "time": {"column": "gps_seconds_of_week", "format": fmt, "week_column": "gps_week"},
            "lat": {"column": "lat_deg", "unit": "deg"},
            "lon": {"column": "lon_deg", "unit": "deg"},
            "height": {"column": "height_m", "unit": "m"},
            "yaw": {"column": "yaw_deg", "unit": "deg"},
            "pitch": {"column": "pitch_deg", "unit": "deg"},
            "roll": {"column": "roll_deg", "unit": "deg"},
        }
        cfg = config(path, time_base=base, columns=columns)
    elif base == "GPS" and fmt == "iso8601":
        cols = {"time": {"column": "gps_label", "format": "iso8601"}}
        cfg = config(path, time_base=base, columns=_canonical_with(cols))
    elif base == "UTC" and fmt == "seconds":
        cols = {"time": {"column": "unix_time_s", "format": "seconds"}}
        cfg = config(path, time_base=base, columns=_canonical_with(cols))
    else:
        cfg = config(path, time_base=base)
    trajectory = ingest(cfg)
    # Times: exactly the sample offsets (integers, then one float conversion).
    assert np.array_equal(trajectory.gps_ns - EPOCH_NS, times_ns)
    np.testing.assert_array_equal(trajectory.time_s, times_ns / NS)
    # Positions: written with 17 significant digits, read back and converted;
    # the round trip through degrees and ECEF costs ~1e-8 m.
    truth = motion.position(times_ns / NS)  # type: ignore[attr-defined]
    np.testing.assert_allclose(trajectory.ecef_m, truth, atol=1e-6)
    # Attitude: the log's yaw, pitch and roll as body-to-NED quaternions.
    expected = motion.attitude(times_ns / NS).quaternion_xyzw()  # type: ignore[attr-defined]
    np.testing.assert_allclose(trajectory.attitude_xyzw, expected, atol=1e-12)


def _canonical_with(override: dict[str, object]) -> dict[str, object]:
    columns: dict[str, object] = {
        "lat": {"column": "lat_deg", "unit": "deg"},
        "lon": {"column": "lon_deg", "unit": "deg"},
        "height": {"column": "height_m", "unit": "m"},
        "yaw": {"column": "yaw_deg", "unit": "deg"},
        "pitch": {"column": "pitch_deg", "unit": "deg"},
        "roll": {"column": "roll_deg", "unit": "deg"},
    }
    columns.update(override)
    return columns


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-01")
@pytest.mark.req("CONV-3.2-02")
def test_same_log_as_gps_and_as_utc_differs_by_the_leap_offset(folder: Path) -> None:
    path = folder / "labels.csv"
    path.write_text(
        "t,lat_deg,lon_deg,height_m\n"
        "2026-03-01T12:00:00.00,-30,140,100\n"
        "2026-03-01T12:00:00.10,-30,140,100\n"
        "2026-03-01T12:00:00.20,-30,140,100\n",
        encoding="utf-8",
    )
    columns = {
        "time": {"column": "t", "format": "iso8601"},
        "lat": {"column": "lat_deg", "unit": "deg"},
        "lon": {"column": "lon_deg", "unit": "deg"},
        "height": {"column": "height_m", "unit": "m"},
    }
    as_gps = ingest(config(path, time_base="GPS", columns=columns))
    as_utc = ingest(config(path, time_base="UTC", columns=columns))
    # GPS led UTC by 18 s in 2026 (design doc 3.2): the same labels read as UTC
    # are 18 s later on the internal timeline, exactly.
    assert np.array_equal(as_utc.time_s - as_gps.time_s, np.full(3, 18.0))
    assert as_utc.time_s.tolist() == [0.0, 0.1, 0.2]


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-02")
@pytest.mark.req("CONV-3.2-03")
@pytest.mark.req("CONV-3.2-05")
def test_boot_relative_log_with_clock_offset(folder: Path) -> None:
    boot = datetime(2026, 3, 1, 11, 0, tzinfo=UTC)
    motion = fixed_site(-30.0, 140.0, 100.0, (0.0, 0.0, 0.0))
    times_ns = sample_times_ns(0, 100_000_000, 5)
    path = write_log(
        folder / "boot.csv", motion, EPOCH, times_ns, time_base="boot", boot_epoch_utc=boot
    )
    plain = ingest(config(path, time_base="boot", boot_epoch_utc="2026-03-01T11:00:00Z"))
    assert np.array_equal(plain.gps_ns - EPOCH_NS, times_ns)
    shifted = ingest(
        config(
            path, time_base="boot", boot_epoch_utc="2026-03-01T11:00:00Z", clock_offset="-0.25 s"
        )
    )
    # true time = log time + clock offset
    assert np.array_equal(shifted.gps_ns - plain.gps_ns, np.full(5, -250_000_000))
    assert shifted.provenance["clock_offset_s"] == -0.25


@pytest.mark.unit
@pytest.mark.req("CONV-4.4-03")
def test_magnetic_heading_becomes_true_heading(folder: Path) -> None:
    path = folder / "mag.csv"
    path.write_text(
        "gps_time_s,lat_deg,lon_deg,height_m,yaw_deg,pitch_deg,roll_deg\n"
        "1456488018,-30,140,100,10,2,-3\n",
        encoding="utf-8",
    )
    trajectory = ingest(config(path, magnetic_declination="11.5 deg"))
    # true heading = magnetic heading + declination (east positive): 10 + 11.5.
    expected = Attitude.from_euler_ypr(math.radians(21.5), math.radians(2), math.radians(-3))
    np.testing.assert_allclose(trajectory.attitude_xyzw[0], expected.quaternion_xyzw(), atol=1e-15)  # type: ignore[index]
    west = ingest(config(path, magnetic_declination="-4 deg"))
    expected = Attitude.from_euler_ypr(math.radians(6), math.radians(2), math.radians(-3))
    np.testing.assert_allclose(west.attitude_xyzw[0], expected.quaternion_xyzw(), atol=1e-15)  # type: ignore[index]


@pytest.mark.unit
def test_declared_units_and_quaternion_columns(folder: Path) -> None:
    path = folder / "units.csv"
    q = Attitude.from_euler_ypr(0.3, -0.1, 0.2).quaternion_xyzw()
    path.write_text(
        "time,LAT,LON,ALT_FT,QX,QY,QZ,QW,ignored\n"
        "1456488018.5,-0.5,2.4,1000," + ",".join(repr(float(v)) for v in q) + ",x\n",
        encoding="utf-8",
    )
    columns = {
        "time": {"column": "time", "format": "seconds"},
        "lat": {"column": "LAT", "unit": "rad"},
        "lon": {"column": "LON", "unit": "rad"},
        "height": {"column": "ALT_FT", "unit": "ft"},
        "qx": "QX",
        "qy": "QY",
        "qz": "QZ",
        "qw": "QW",
    }
    trajectory = ingest(config(path, columns=columns))
    # 1000 ft = 304.8 m (international foot).
    np.testing.assert_allclose(trajectory.ecef_m[0], geodetic_to_ecef(-0.5, 2.4, 304.8), atol=1e-8)
    np.testing.assert_allclose(trajectory.attitude_xyzw[0], q, atol=1e-15)  # type: ignore[index]


@pytest.mark.unit
@pytest.mark.req("CONV-3.3-03")
def test_missing_cells_are_gaps_not_zeros(folder: Path) -> None:
    path = folder / "gaps.csv"
    path.write_text(
        "gps_time_s,lat_deg,lon_deg,height_m,yaw_deg,pitch_deg,roll_deg\n"
        "1456488018.0,-30,140,100,0,0,0\n"
        "1456488018.1,,140,100,0,0,0\n"
        "1456488018.2,-30,140,NaN,1,,0\n"
        "1456488018.3,-30,140,100,2,0,0\n",
        encoding="utf-8",
    )
    trajectory = ingest(config(path))
    position_ok = ~np.isnan(trajectory.ecef_m).any(axis=1)
    attitude_ok = ~np.isnan(trajectory.attitude_xyzw).any(axis=1)  # type: ignore[arg-type]
    assert position_ok.tolist() == [True, False, False, True]
    assert attitude_ok.tolist() == [True, True, False, True]
    assert np.isnan(trajectory.ecef_m[1]).all()


@pytest.mark.unit
def test_log_without_attitude(folder: Path) -> None:
    path = folder / "noatt.csv"
    path.write_text(
        "gps_time_s,lat_deg,lon_deg,height_m\n1456488018,-30,140,100\n", encoding="utf-8"
    )
    assert ingest(config(path)).attitude_xyzw is None
    with pytest.raises(IngestError, match="no yaw"):
        ingest(config(path, magnetic_declination="2 deg"))


@pytest.mark.unit
@pytest.mark.req("CONV-4.2-03")
@pytest.mark.req("CONV-4.3-03")
def test_log_in_gda94_with_orthometric_heights(folder: Path, tmp_path: Path) -> None:
    grid = australia_linear_grid(tmp_path / "grids" / "ahd.gtx")
    path = folder / "gda94.csv"
    path.write_text(
        "gps_time_s,lat_deg,lon_deg,height_m\n1456488018,-30.25,140.5,215\n", encoding="utf-8"
    )
    trajectory = ingest(config(path, crs="EPSG:4283", height_datum="AHD"), {"AHD": grid})
    lat, lon, h = ecef_to_geodetic(trajectory.ecef_m[0])
    # Transformed horizontally (GDA94 -> GDA2020), then h = H + N.
    assert (math.degrees(float(lat)), math.degrees(float(lon))) != (-30.25, 140.5)
    n = float(linear_undulation(np.degrees(lat), np.degrees(lon)))
    assert float(h) == pytest.approx(215.0 + n, abs=1e-6)
    position = trajectory.provenance["position"]
    assert isinstance(position, dict)
    assert str(position["operation"]).startswith("GDA94 to GDA2020")


BAD = "gps_time_s,lat_deg,lon_deg,height_m\n"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("content", "fields", "message"),
    [
        (b"", {}, "the file is empty"),
        (BAD.encode(), {}, "no data rows"),
        (b"\xff\xfe\x00", {}, "not UTF-8"),
        ((BAD + "1,2,3\n").encode(), {}, "line 2: 3 fields, but the header has 4"),
        ((BAD + "1456488018,-30,140,abc\n").encode(), {}, "line 2: column 'height_m': not a num"),
        ((BAD + "1456488018,-30,140,inf\n").encode(), {}, "not finite"),
        ((BAD + ",-30,140,1\n").encode(), {}, "line 2: the time is missing"),
        ((BAD + "10,-30,140,1\n9,-30,140,1\n").encode(), {}, "line 3: time does not increase"),
        ((BAD + "10,-30,140,1\n10,-30,140,1\n").encode(), {}, "line 3: time does not increase"),
        ((BAD + "x,-30,140,1\n").encode(), {}, "column 'gps_time_s': line 2: not a number"),
        (b"t,lat_deg,lon_deg,height_m\n1,-30,140,1\n", {}, "no column 'gps_time_s'"),
        (b"a,a\n1,2\n", {}, "duplicate column names"),
        ((BAD.rstrip() + ",yaw_deg\n1,2,3,4,5\n").encode(), {}, "give all three attitude columns"),
        ((BAD + "1456488018,-30,140,1\n").encode(), {"height_datum": "AHD"}, "needs a geoid"),
    ],
)  # fmt: skip
def test_unreadable_logs_name_the_file_and_line(
    folder: Path, content: bytes, fields: dict[str, object], message: str
) -> None:
    path = folder / "bad.csv"
    path.write_bytes(content)
    with pytest.raises(IngestError, match=message) as info:
        ingest(config(path, **fields))
    assert str(path.resolve()) in str(info.value)


@pytest.mark.unit
def test_byte_order_mark_and_blank_lines(folder: Path) -> None:
    path = folder / "bom.csv"
    path.write_bytes(
        b"\xef\xbb\xbf" + (BAD + "1456488018,-30,140,1\n\n1456488019,-30,140,1\n").encode()
    )
    assert len(ingest(config(path))) == 2


@pytest.mark.unit
def test_missing_file(folder: Path) -> None:
    with pytest.raises(IngestError, match="cannot read"):
        ingest(config(folder / "nope.csv"))


Write = Callable[[str, str], Path]


@pytest.mark.unit
@pytest.mark.req("CONV-4.1-01")
def test_ingest_a_platform_from_a_scenario(folder: Path) -> None:
    # The design doc example layout: uav1's log at logs/uav1.csv, GPS time base.
    from design_doc import example_scenario_yaml

    (folder / "logs").mkdir()
    write_log(
        folder / "logs" / "uav1.csv",
        circular_orbit(-30.0, 140.0, 1000.0, 800.0, 60.0),
        datetime(2026, 1, 1, tzinfo=UTC),
        sample_times_ns(0, 100_000_000, 50),
    )
    scenario = load_scenario_text(example_scenario_yaml(), folder / "scenario.yaml")
    trajectory = ingest_platform(scenario, "uav1")
    assert len(trajectory) == 50
    assert trajectory.time_s[0] == 0.0 and trajectory.time_s[-1] == pytest.approx(4.9)
    assert trajectory.provenance["reference_point"] == "imu"
    assert trajectory.provenance["columns_declared"] is False
    with pytest.raises(IngestError, match="fixed site"):
        ingest_platform(scenario, "gcs")
    with pytest.raises(IngestError, match="no platform"):
        ingest_platform(scenario, "nobody")


@pytest.mark.unit
def test_trajectory_record_checks_its_shape(folder: Path) -> None:
    from link_lyrebird.ingest import RawSource, Trajectory

    source = RawSource(path=folder, sha256="0" * 64, size_bytes=0)
    with pytest.raises(ValueError, match="one row per sample"):
        Trajectory("p", np.zeros(2), np.zeros(2, dtype=np.int64), np.zeros((3, 3)), None, source)
    with pytest.raises(ValueError, match="attitude"):
        Trajectory(
            "p",
            np.zeros(1),
            np.zeros(1, dtype=np.int64),
            np.zeros((1, 3)),
            np.zeros((2, 4)),
            source,
        )
    with pytest.raises(ValueError, match="strictly increasing"):
        Trajectory("p", np.zeros(2), np.zeros(2, dtype=np.int64), np.zeros((2, 3)), None, source)


@pytest.mark.unit
def test_os_independent_paths(folder: Path) -> None:
    # The adapter receives an absolute path from the scenario loader; nothing
    # depends on the working directory.
    path = write_log(
        folder / "log.csv", fixed_site(0.0, 0.0, 0.0, (0, 0, 0)), EPOCH, sample_times_ns(0, NS, 3)
    )
    cwd = Path.cwd()
    try:
        os.chdir(folder.parent.parent)
        assert len(ingest(config(path))) == 3
    finally:
        os.chdir(cwd)
