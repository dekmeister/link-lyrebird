"""Ingestion: log adapters that turn raw files into trajectories in internal conventions.

Adapters are looked up by the scenario's ``trajectory.adapter`` name. Each
reads its raw file once, never writes it, and records its SHA-256 hash
(design doc section 11, step 1).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from rflink.ingest.csv_generic import read_csv_trajectory
from rflink.ingest.trajectory import IngestError, RawSource, Trajectory, read_raw
from rflink.scenario import Scenario
from rflink.scenario.schema import Trajectory as TrajectoryConfig
from rflink.timeline.timebase import datetime_to_gps_ns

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
    return ingest_trajectory(
        config,
        platform_id=platform_id,
        epoch_gps_ns=datetime_to_gps_ns(scenario.document.scenario.epoch_utc),
        geoid_grids=scenario.document.environment.geoid_grids,
    )


def ingest_trajectory(
    config: TrajectoryConfig,
    *,
    platform_id: str,
    epoch_gps_ns: int,
    geoid_grids: Mapping[str, Path],
) -> Trajectory:
    """Read one log with the adapter its configuration names."""
    adapter = ADAPTERS[config.adapter]
    return adapter(
        config, platform_id=platform_id, epoch_gps_ns=epoch_gps_ns, geoid_grids=geoid_grids
    )


__all__ = [
    "ADAPTERS",
    "IngestError",
    "RawSource",
    "Trajectory",
    "ingest_platform",
    "ingest_trajectory",
    "read_raw",
]
