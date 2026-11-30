"""A scenario's terrain: DEM, buildings and effective Earth radius (design doc 7).

Opened once per run (or per CLI command) from ``environment``; gives raw path
profiles between two ground points with buildings merged (design doc 7.2,
7.4) and the effective Earth radius k R1 (design doc 7.3; decision 0019).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from link_lyrebird.geometry.clearance import effective_radius_m
from link_lyrebird.geometry.profile import Profile, extract_profile
from link_lyrebird.ingest.buildings import BuildingSet, open_buildings
from link_lyrebird.ingest.dem import DemReader, open_dem
from link_lyrebird.scenario.schema import Environment


@dataclass(frozen=True)
class Terrain:
    dem: DemReader
    buildings: BuildingSet | None
    k_factor: float

    @property
    def effective_radius_m(self) -> float:
        return effective_radius_m(self.k_factor)

    def profile(
        self,
        lat1_rad: float,
        lon1_rad: float,
        lat2_rad: float,
        lon2_rad: float,
        *,
        equal_spacing: bool = False,
    ) -> Profile:
        """Raw profile from point 1 (transmit) to point 2, at the DEM's native spacing.

        The spacing is taken at the mean latitude of the two ends; the points
        where the path crosses the DEM's lines of pixel centres are added
        (decision 0019), unless ``equal_spacing`` asks for equally spaced points
        only (ITM's PFL format has one spacing; decision 0021).
        Raises TerrainError if a geoid grid or a CRS transformation fails.
        """
        spacing = self.dem.spacing_m(0.5 * (lat1_rad + lat2_rad))
        merge = None if self.buildings is None else self.buildings.merge
        return extract_profile(
            lat1_rad,
            lon1_rad,
            lat2_rad,
            lon2_rad,
            self.dem.ellipsoidal_height_m,
            spacing,
            merge,
            None if equal_spacing else self.dem.grid_crossings,
        )

    def describe(self) -> dict[str, object]:
        """Provenance for the run manifest."""
        from link_lyrebird.ingest.gis import gdal_versions

        dem = self.dem.info
        b = None if self.buildings is None else self.buildings.info
        versions = gdal_versions()
        return {
            "dem": {
                "path": str(dem.path),
                "crs": dem.crs,
                "crs_name": dem.crs_name,
                "vertical_datum": dem.vertical_datum,
                "kind": dem.kind,
                "size": [dem.width, dem.height],
                "pixel_size": list(dem.pixel_size),
                "horizontal_operation": dem.horizontal_operation,
                "geoid_grid": None if dem.geoid_grid is None else str(dem.geoid_grid),
                "sampling": "bilinear between pixel centres (design doc 7.1)",
            },
            "buildings": None
            if b is None
            else {
                "path": str(b.path),
                "crs": b.crs,
                "features": b.features,
                "height_attribute": b.height_attribute,
                "height": b.height,
                "height_datum": b.height_datum,
                "dem_rule": b.dem_rule,
            },
            "k_factor": self.k_factor,
            "effective_radius_m": self.effective_radius_m,
            "effective_radius_source": "k x R1, R1 = (2a + b) / 3 of WGS 84 (decision 0019)",
            "gdal": {
                "rasterio": versions.rasterio,
                "rasterio_gdal": versions.rasterio_gdal,
                "pyogrio": versions.pyogrio,
                "pyogrio_gdal": versions.pyogrio_gdal,
            },
        }

    def files(self) -> list[tuple[str, Path]]:
        out = [("dem", self.dem.info.path)]
        if self.buildings is not None:
            out.append(("buildings", self.buildings.info.path))
        return out


def open_terrain(environment: Environment, geoid_grids: Mapping[str, Path]) -> Terrain | None:
    """The scenario's terrain, or None if it has no DEM. Raises TerrainError."""
    if environment.dem is None:
        return None
    dem = open_dem(
        environment.dem.path, environment.dem.vertical_datum, environment.dem.kind, geoid_grids
    )
    buildings = None
    b = environment.buildings
    if b is not None:
        buildings = open_buildings(
            b.path, b.height_attribute, b.height, b.height_datum, b.dem_rule, geoid_grids
        )
    if not math.isfinite(environment.k_factor):
        raise ValueError("k_factor must be finite")
    return Terrain(dem, buildings, environment.k_factor)
