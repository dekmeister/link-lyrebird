"""Tables a run stores only so that the viewer can draw them (decision 0025).

``patterns.parquet``: the gain of each antenna used by a link, on a grid of
directions in the antenna frame. The grid is for drawing: the peak of a beam
narrower than it can fall between two directions. The gains used in the budget
are in the results file.

``buildings.parquet``: building footprints as rings in WGS 84 with the heights to
extrude them between. The heights the propagation models used, which follow the
merge rule along each path (design doc 7.4), are in ``profiles.parquet``.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from link_lyrebird.antenna.pattern import GainPattern
from link_lyrebird.results.table import Column, Kind, ResultsTable
from link_lyrebird.terrain import Terrain

PATTERN_STEP_DEG = 2
"""Spacing of the display grid in theta (0 to 180) and phi (0 to 358)."""


def patterns_table(patterns: Mapping[str, GainPattern]) -> ResultsTable:
    """Gains by antenna reference, in theta then phi order."""
    theta = np.radians(np.arange(0, 181, PATTERN_STEP_DEG, dtype=np.float64))
    phi = np.radians(np.arange(0, 360, PATTERN_STEP_DEG, dtype=np.float64))
    theta, phi = (grid.ravel() for grid in np.meshgrid(theta, phi, indexing="ij"))
    refs = sorted(patterns)
    gains = [np.asarray(patterns[ref].gain_dbi(theta, phi), dtype=np.float64) for ref in refs]
    return ResultsTable(
        (
            Column(
                "antenna",
                Kind.STRING,
                np.repeat(np.array(refs, dtype=object), theta.size),
                "antenna reference, platform/antenna",
            ),
            Column("theta_rad", Kind.FLOAT64, np.tile(theta, len(refs)), "from antenna +z"),
            Column("phi_rad", Kind.FLOAT64, np.tile(phi, len(refs)), "from antenna +x toward +y"),
            Column("gain_dbi", Kind.FLOAT64, np.concatenate(gains), "gain in that direction"),
        )
    )


def buildings_table(terrain: Terrain) -> ResultsTable | None:
    """One row per footprint vertex, or None without buildings.

    ``base_m`` is the lowest DEM height at the exterior ring's vertices, null if any of
    them has none. ``top_m`` is that base plus the height above ground, or the absolute
    top converted to an ellipsoidal height (its highest value over those vertices).
    """
    rings = [] if terrain.buildings is None else terrain.buildings.rings()
    if not rings:
        return None
    lat = np.concatenate([r.lat_rad for r in rings])
    lon = np.concatenate([r.lon_rad for r in rings])
    ground = terrain.dem.ellipsoidal_height_m(lat, lon)
    sizes = [r.lat_rad.size for r in rings]
    starts = np.concatenate([[0], np.cumsum(sizes)])
    base_of: dict[tuple[int, int], float] = {}
    base, top = np.empty(len(rings)), np.empty(len(rings))
    for n, ring in enumerate(rings):
        key = (ring.building, ring.polygon)
        if ring.ring == 0:
            base_of[key] = float(np.min(ground[starts[n] : starts[n + 1]]))  # NaN if any is
        base[n] = base_of.get(key, np.nan)
        top[n] = (
            base[n] + ring.above_ground_m if np.isnan(ring.absolute_top_m) else ring.absolute_top_m
        )

    def integers(name: str, values: list[int], text: str) -> Column:
        return Column(name, Kind.INT64, np.repeat(np.array(values, dtype=np.int64), sizes), text)

    return ResultsTable(
        (
            integers("building", [r.building for r in rings], "feature number in the file, from 0"),
            integers("polygon", [r.polygon for r in rings], "polygon of the feature, from 0"),
            integers("ring", [r.ring for r in rings], "0 is the exterior; others are holes"),
            Column("lat_rad", Kind.FLOAT64, lat, "WGS 84 latitude of the vertex"),
            Column("lon_rad", Kind.FLOAT64, lon, "WGS 84 longitude of the vertex"),
            Column(
                "base_m",
                Kind.FLOAT64,
                np.repeat(base, sizes),
                "lowest DEM height at the exterior vertices, ellipsoidal; for display only",
            ),
            Column(
                "top_m",
                Kind.FLOAT64,
                np.repeat(top, sizes),
                "top of the extruded footprint, ellipsoidal; for display only",
            ),
        )
    )
