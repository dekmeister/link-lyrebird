"""The tile grid: EPSG:4326, TMS numbering, two root tiles.

Level z has 2^(z+1) columns and 2^z rows of square tiles, 180 / 2^z degrees on
a side. Column x counts east from longitude -180; row y counts **north** from
latitude -90 (TMS). Degrees throughout: these are tile coordinates, at a
boundary, and never enter the analysis.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Bounds:
    west_deg: float
    south_deg: float
    east_deg: float
    north_deg: float


@dataclass(frozen=True)
class TileRange:
    """Columns and rows, inclusive at both ends."""

    first_x: int
    first_y: int
    last_x: int
    last_y: int

    @property
    def count(self) -> int:
        return (self.last_x - self.first_x + 1) * (self.last_y - self.first_y + 1)

    def tiles(self) -> list[tuple[int, int]]:
        return [
            (x, y)
            for x in range(self.first_x, self.last_x + 1)
            for y in range(self.first_y, self.last_y + 1)
        ]


def tile_side_deg(z: int) -> float:
    return math.ldexp(180.0, -z)


def tile_bounds(z: int, x: int, y: int) -> Bounds:
    side = tile_side_deg(z)
    return Bounds(
        -180.0 + x * side, -90.0 + y * side, -180.0 + (x + 1) * side, -90.0 + (y + 1) * side
    )


def covering(bounds: Bounds, z: int) -> TileRange:
    """The tiles of level z that overlap ``bounds``; level 0 is always both root tiles.

    A tile that only touches the bounds along an edge is left out.
    """
    if z == 0:
        return TileRange(0, 0, 1, 0)
    side = tile_side_deg(z)

    def span(low: float, high: float, origin: float, count: int) -> tuple[int, int]:
        first = min(max(math.floor((low - origin) / side), 0), count - 1)
        last = min(max(math.ceil((high - origin) / side) - 1, first), count - 1)
        return first, last

    first_x, last_x = span(bounds.west_deg, bounds.east_deg, -180.0, 2 ** (z + 1))
    first_y, last_y = span(bounds.south_deg, bounds.north_deg, -90.0, 2**z)
    return TileRange(first_x, first_y, last_x, last_y)


def level_for(spacing_deg: float, intervals: int) -> int:
    """The first level whose tiles, cut into ``intervals``, are no coarser than ``spacing_deg``."""
    return max(0, math.ceil(math.log2(180.0 / (intervals * spacing_deg)) - 1e-9))
