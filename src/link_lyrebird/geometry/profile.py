"""Path profiles along the WGS 84 geodesic (design doc 7.2).

A profile is sampled between two antennas' ground points (the points on the
ellipsoid below each antenna) along the WGS 84 geodesic, at a spacing no
coarser than the DEM's native resolution. Each point stores:

- ``distance_m``: geodesic distance from the first (transmit) end;
- ``lat_rad``, ``lon_rad``: WGS 84 position;
- ``terrain_m``: DEM height above the WGS 84 ellipsoid (the surface the DEM
  holds: bare earth for a DTM, the top of canopy and roofs for a DSM);
- ``height_m``: the height used for propagation, above the WGS 84 ellipsoid:
  ``terrain_m`` with buildings merged (design doc 7.4), equal to it where no
  building stands;
- ``building``: True where a building footprint set ``height_m``;
- ``undulation_m``: geoid undulation N of a named datum, once attached with
  :meth:`Profile.with_geoid`, so a model can be given heights above mean sea
  level, H = h - N (design doc 4.3).

The profile is "raw": no Earth curvature or refraction is applied to the
heights (design doc 7.2). :meth:`Profile.curved` gives the heights relative to
the chord for a model that does not handle curvature itself.

A point with no terrain (nodata or outside the DEM) has NaN heights; the
profile is then incomplete and a model must not use it (design doc 7.1).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
import numpy.typing as npt

from link_lyrebird.geometry.datum import GeoidGrid
from link_lyrebird.geometry.geodesic import geodesic_direct, geodesic_inverse, geodesic_points

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

HeightSampler = Callable[[FloatArray, FloatArray], FloatArray]
"""(lat_rad, lon_rad) -> ellipsoidal height in metres, NaN where missing."""

CrossingFinder = Callable[[FloatArray, FloatArray, FloatArray], FloatArray]
"""(distance_m, lat_rad, lon_rad) of points along a path -> extra distances to sample."""

SurfaceMerger = Callable[[FloatArray, FloatArray, FloatArray], tuple[FloatArray, BoolArray]]
"""(lat_rad, lon_rad, terrain_m) -> (height_m, building mask); see ingest.buildings."""


@dataclass(frozen=True)
class Profile:
    """A raw terrain profile; see the module docstring for the fields."""

    distance_m: FloatArray
    lat_rad: FloatArray
    lon_rad: FloatArray
    terrain_m: FloatArray
    height_m: FloatArray
    building: BoolArray
    undulation_m: FloatArray | None = None
    datum: str | None = None
    """The vertical datum ``undulation_m`` belongs to."""

    @property
    def length_m(self) -> float:
        return float(self.distance_m[-1])

    @property
    def complete(self) -> bool:
        """True if every point has a height (no nodata, inside coverage)."""
        return not bool(np.any(np.isnan(self.height_m)))

    def missing_at_m(self) -> FloatArray:
        """Distances of points with no height."""
        return self.distance_m[np.isnan(self.height_m)]

    def with_geoid(self, grid: GeoidGrid) -> Profile:
        """The same profile with N from ``grid`` attached (raises DatumError off the grid)."""
        return replace(
            self, undulation_m=grid.undulation_m(self.lat_rad, self.lon_rad), datum=grid.datum
        )

    @property
    def msl_m(self) -> FloatArray:
        """Heights above mean sea level of the attached datum, H = h - N (design doc 4.3)."""
        if self.undulation_m is None:
            raise ValueError("no geoid attached to the profile; call with_geoid first")
        return self.height_m - self.undulation_m

    def curved(self, effective_radius_m: float) -> FloatArray:
        """Heights with the Earth's bulge added, for models that do not handle curvature.

        h_i + d_i (d - d_i) / (2 a_e): the height of each point above the chord
        between the end points' sea-level positions, for an effective Earth
        radius a_e (the same correction as the 500 C_e d_i (d - d_i) term of
        ITU-R P.526-16 eq. 49, which is in m for km and km^-1). Never applied
        to the raw profile handed to models that handle curvature (design doc 7.2).
        """
        d = self.length_m
        return self.height_m + self.distance_m * (d - self.distance_m) / (2.0 * effective_radius_m)


def point_count(distance_m: float, max_spacing_m: float) -> int:
    """Points needed so that no gap exceeds ``max_spacing_m`` (both ends included, at least 2)."""
    if not max_spacing_m > 0:
        raise ValueError(f"profile spacing must be positive, got {max_spacing_m} m")
    return max(2, math.ceil(distance_m / max_spacing_m) + 1)


def extract_profile(
    lat1_rad: float,
    lon1_rad: float,
    lat2_rad: float,
    lon2_rad: float,
    sampler: HeightSampler,
    max_spacing_m: float,
    merge: SurfaceMerger | None = None,
    crossings: CrossingFinder | None = None,
) -> Profile:
    """Sample a profile along the geodesic from point 1 (transmit) to point 2 (receive).

    ``max_spacing_m`` is the largest allowed gap between points (the DEM's
    native spacing, design doc 7.2); points are equally spaced in geodesic
    distance with both ground points included. ``crossings`` adds the points
    where the path crosses the DEM's lines of pixel centres (decision 0019), so
    the points are then not equally spaced (ITU-R P.526-16 section 4.5 allows
    that). ``merge`` adds buildings.
    """
    inverse = geodesic_inverse(lat1_rad, lon1_rad, lat2_rad, lon2_rad)
    distance = float(inverse.distance_m)
    count = point_count(distance, max_spacing_m)
    lat, lon, dist = geodesic_points(lat1_rad, lon1_rad, lat2_rad, lon2_rad, count)
    if crossings is not None and count > 2:
        extra = crossings(dist, lat, lon)
        # Keep crossings strictly inside the path and not within 1 mm of a regular point.
        extra = extra[(extra > 1e-3) & (extra < distance - 1e-3)]
        if extra.size:
            merged = np.unique(np.concatenate([dist, extra]))
            keep = np.concatenate([[True], np.diff(merged) > 1e-3])
            merged = merged[keep]
            merged[-1] = distance
            lat_x, lon_x, _ = geodesic_direct(
                np.full(merged.size, lat1_rad),
                np.full(merged.size, lon1_rad),
                np.full(merged.size, float(inverse.azimuth1_rad)),
                merged,
            )
            lat_x[0], lon_x[0] = lat1_rad, lon1_rad
            lat_x[-1], lon_x[-1] = lat2_rad, lon2_rad
            lat, lon, dist = lat_x, lon_x, merged
            count = dist.size
    terrain = np.asarray(sampler(lat, lon), dtype=np.float64)
    if merge is None:
        height, building = terrain.copy(), np.zeros(count, dtype=bool)
    else:
        height, building = merge(lat, lon, terrain)
    return Profile(dist, lat, lon, terrain, height, building)
