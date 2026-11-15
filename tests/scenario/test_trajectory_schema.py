"""Trajectory options in scenario files (Stage 4; decision 0010)."""

from collections.abc import Callable
from pathlib import Path

import pytest

from link_lyrebird.scenario import ScenarioSchemaError, load_scenario

WriteScenario = Callable[..., Path]
ANCHOR = "      reference_point: imu\n"


def with_trajectory(example: str, extra: str) -> str:
    assert example.count(ANCHOR) == 1
    return example.replace(ANCHOR, ANCHOR + extra)


@pytest.mark.unit
@pytest.mark.req("CONV-3.2-02")
@pytest.mark.req("CONV-3.2-03")
def test_trajectory_options_load(write_scenario: WriteScenario, example_yaml: str) -> None:
    text = with_trajectory(
        example_yaml.replace("time_base: GPS", "time_base: boot"),
        "      boot_epoch_utc: 2026-01-01T00:00:00Z\n"
        "      clock_offset: -250 ms\n"
        "      magnetic_declination: 11.5 deg\n"
        "      columns:\n"
        "        time: {column: t_boot, format: seconds}\n"
        "        lat: {column: Lat, unit: deg}\n"
        "        lon: {column: Lon, unit: deg}\n"
        "        height: {column: Alt, unit: ft}\n"
        "        yaw: {column: Hdg, unit: deg}\n"
        "        pitch: {column: Pitch, unit: deg}\n"
        "        roll: {column: Roll, unit: rad}\n",
    )
    trajectory = load_scenario(write_scenario(text)).document.platforms[0].trajectory
    assert trajectory is not None
    assert trajectory.clock_offset_s == -0.25
    assert trajectory.columns is not None
    assert trajectory.columns.height.unit == "ft"


BASE_COLUMNS = (
    "lat: {column: a, unit: deg}, lon: {column: b, unit: deg}, height: {column: c, unit: m}"
)
TIME = "time: {column: t, format: seconds}"


def columns(*parts: str) -> tuple[str, str]:
    """A change that adds a columns block built from the given entries."""
    return (ANCHOR, ANCHOR + "      columns: {" + ", ".join(parts) + "}\n")


EULER = (
    "yaw: {column: y, unit: deg}",
    "pitch: {column: p, unit: deg}",
    "roll: {column: r, unit: deg}",
)
QUATERNION = ("qx: x", "qy: y", "qz: z", "qw: w")


@pytest.mark.unit
@pytest.mark.req("CONV-4.1-01")
@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("time_base: GPS", "time_base: boot"), "boot_epoch_utc is required"),
        (
            (ANCHOR, ANCHOR + "      boot_epoch_utc: 2026-01-01T00:00:00Z\n"),
            "only for, time_base boot",
        ),
        ((ANCHOR, ""), "required key 'reference_point' is missing"),
        ((ANCHOR, ANCHOR + "      clock_offset: 0.25\n"), "a unit is required"),
        (
            columns("time: {column: t, format: gps_week_seconds}", BASE_COLUMNS),
            "week_column is required",
        ),
        (
            columns(TIME, BASE_COLUMNS.replace("unit: deg}, lon", "unit: ft}, lon")),
            "'ft' is a length unit",
        ),
        (columns(TIME, BASE_COLUMNS, EULER[0]), "all of yaw, pitch and roll"),
        (columns(TIME, BASE_COLUMNS, QUATERNION[0]), "all of qx, qy, qz and qw"),
        (columns(TIME, BASE_COLUMNS, *EULER, *QUATERNION), "not both"),
        (
            columns(TIME, BASE_COLUMNS.replace("unit: deg}, lon", "unit: 5}, lon")),
            "a unit must be text",
        ),
    ],
)
def test_trajectory_option_rules(
    write_scenario: WriteScenario,
    example_yaml: str,
    change: tuple[str, str],
    message: str,
) -> None:
    old, new = change
    assert example_yaml.count(old) == 1
    with pytest.raises(ScenarioSchemaError, match=message):
        load_scenario(write_scenario(example_yaml.replace(old, new)))
