"""One-off conversion of a scenario's DEM and imagery into viewer tiles (design doc 12.2).

Display only: no analysis reads a tile, and no exported number comes from one.
"""

from link_lyrebird.tiles.build import TilesError, build_tiles

__all__ = ["TilesError", "build_tiles"]
