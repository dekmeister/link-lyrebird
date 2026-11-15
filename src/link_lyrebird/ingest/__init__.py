"""Ingestion: log adapters that turn raw files into trajectories in internal conventions.

Adapters are looked up by the scenario's ``trajectory.adapter`` name. Each
reads its raw file once, never writes it, and records its SHA-256 hash
(design doc section 11, step 1).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from link_lyrebird.ingest.csv_generic import read_csv_trajectory
from link_lyrebird.ingest.trajectory import IngestError, RawSource, Trajectory, read_raw
from link_lyrebird.scenario import Scenario
from link_lyrebird.scenario.schema import Trajectory as TrajectoryConfig
from link_lyrebird.timeline.leapseconds import (
    BUILT_IN,
    LeapSecondError,
    LeapSecondTable,
    select_table,
)
from link_lyrebird.timeline.timebase import datetime_to_gps_ns

LogAdapter = Callable[..., Trajectory]

ADAPTERS: Mapping[str, LogAdapter] = {"csv_generic": read_csv_trajectory}


def ingest_platform(scenario: Scenario, platform_id: str) -> Trajectory:
    """Read the log of a platform in a scenario into a :class:`Trajectory`."""
    for platform in scenario.document.platforms:
        if platform.id == platform_id:
            break
    else:
        raise IngestError(f"no platform {platform_id!r} in {scenario.source}")
    config = platform.trajectory
    if config is None:
        raise IngestError(f"platform {platform_id!r} is a fixed site; it has no log")
    try:
        table = scenario_leap_seconds(scenario)
        epoch_gps_ns = datetime_to_gps_ns(scenario.document.scenario.epoch_utc, table)
    except LeapSecondError as exc:
        raise IngestError(f"{scenario.source}: scenario.epoch_utc: {exc}") from exc
    return ingest_trajectory(
        config,
        platform_id=platform_id,
        epoch_gps_ns=epoch_gps_ns,
        geoid_grids=scenario.document.environment.geoid_grids,
        leap_seconds=table,
    )


def scenario_leap_seconds(scenario: Scenario) -> LeapSecondTable:
    """The leap-second table a scenario selects (decision 0010, owner amendment 1)."""
    config = scenario.document.scenario.leap_seconds
    return select_table(config.file, config.assume_none_after_expiry)


def ingest_trajectory(
    config: TrajectoryConfig,
    *,
    platform_id: str,
    epoch_gps_ns: int,
    geoid_grids: Mapping[str, Path],
    leap_seconds: LeapSecondTable = BUILT_IN,
) -> Trajectory:
    """Read one log with the adapter its configuration names."""
    adapter = ADAPTERS[config.adapter]
    return adapter(
        config,
        platform_id=platform_id,
        epoch_gps_ns=epoch_gps_ns,
        geoid_grids=geoid_grids,
        leap_seconds=leap_seconds,
    )


__all__ = [
    "ADAPTERS",
    "IngestError",
    "RawSource",
    "Trajectory",
    "ingest_platform",
    "ingest_trajectory",
    "read_raw",
    "scenario_leap_seconds",
]
