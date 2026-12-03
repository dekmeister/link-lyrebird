"""Horizontal and vertical datum handling at ingestion (design doc sections 4.2, 4.3).

Horizontal (decision 0007):

- WGS 84, ITRF2014 and GDA2020 are treated as equivalent (design doc 4.2, a
  stated approximation). Coordinates in any of them pass through unchanged.
- Coordinates in any other geographic CRS with an EPSG code are transformed
  through PROJ to whichever of the three it reaches most accurately. A
  candidate transformation is used only if PROJ states its accuracy, the
  accuracy is better than 1 m, it is not a null operation, and it is not
  time-dependent (no coordinate epoch is available, so a time-dependent
  operation would silently use its reference epoch). If no candidate
  qualifies, the CRS is rejected: data in it must be transformed first.

  This rule is why a GDA94 input is transformed: PROJ's own "GDA94 to WGS 84"
  operations are null transformations with 3 m accuracy, so asking PROJ for
  GDA94 to WGS 84 directly would pass the coordinates through unchanged.

Vertical:

- Internal heights are WGS 84 ellipsoidal. Every height declares its datum;
  there is no default.
- ``WGS84_ellipsoid``: the height is already ellipsoidal (the declared CRS
  must be one of the equivalent frames). ``ellipsoidal``: the height is
  ellipsoidal in the declared CRS and is transformed with it.
- Any other name is an orthometric datum, converted with the geoid grid the
  scenario names for it: h = H + N (design doc 4.3), with N from the grid at
  the transformed horizontal position. The grid's own frame is taken as
  equivalent to WGS 84, as above.

PROJ network access is switched off when this module is imported, whatever
the environment says, so no grid is ever fetched (CLAUDE.md rule 9).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pyproj
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError, ProjError
from pyproj.transformer import TransformerGroup

FloatArray = npt.NDArray[np.float64]

# Public pyproj API, re-exported implicitly from pyproj._network.
pyproj.network.set_network_enabled(False)  # type: ignore[attr-defined]

WGS84_ELLIPSOIDAL = "WGS84_ellipsoid"
"""Vertical datum name: height above the WGS 84 ellipsoid."""
ELLIPSOIDAL = "ellipsoidal"
"""Vertical datum name: height above the ellipsoid of the declared horizontal CRS."""
RESERVED_VERTICAL_DATUMS = frozenset({WGS84_ELLIPSOIDAL, ELLIPSOIDAL})

DEFAULT_CRS = "EPSG:4326"
"""Horizontal CRS when a position gives none (WGS 84; decision 0007)."""

# Frames treated as equivalent to WGS 84 (design doc 4.2), as 3D geographic CRSs.
_EQUIVALENT_TARGETS = ("EPSG:4979", "EPSG:7843", "EPSG:7912")  # WGS 84, GDA2020, ITRF2014
# A transformation must be better than this to be used (design doc 4.2: older
# datums "differ by more than a metre and must be transformed").
MAX_TRANSFORMATION_ACCURACY_M = 1.0


class DatumError(ValueError):
    """A CRS, vertical datum or geoid grid cannot be used; the message says why."""


def _datum_id(crs: CRS) -> tuple[str, str] | None:
    ident = crs.datum.to_json_dict().get("id") if crs.datum is not None else None
    if not isinstance(ident, dict):
        return None
    return (str(ident.get("authority")), str(ident.get("code")))


_EQUIVALENT_DATUMS = frozenset(
    d for d in (_datum_id(CRS.from_user_input(code)) for code in _EQUIVALENT_TARGETS) if d
)


def _parse_crs(code: str) -> CRS:
    try:
        crs = CRS.from_user_input(code)
    except CRSError as exc:
        raise DatumError(f"unknown CRS {code!r}: {exc}") from exc
    if not crs.is_geographic:
        raise DatumError(
            f"CRS {code!r} ({crs.name}) is not geographic; positions must be given as "
            "latitude and longitude"
        )
    if crs.is_compound or crs.is_vertical:
        raise DatumError(
            f"CRS {code!r} ({crs.name}) includes a vertical datum; give a horizontal CRS and "
            "declare the height datum separately"
        )
    return crs


def is_equivalent_frame(code: str) -> bool:
    """True if the CRS is WGS 84, GDA2020 or ITRF2014 (no transformation applied)."""
    return _datum_id(_parse_crs(code)) in _EQUIVALENT_DATUMS


def _usable(transformer: Transformer) -> str | None:
    """Return why a candidate transformation cannot be used, or None if it can."""
    definition = transformer.definition
    accuracy = transformer.accuracy
    if accuracy is None or accuracy < 0:
        return "accuracy unknown"
    if not accuracy < MAX_TRANSFORMATION_ACCURACY_M:
        return f"accuracy {accuracy} m is not better than {MAX_TRANSFORMATION_ACCURACY_M} m"
    if "t_epoch=" in definition or "proj=deformation" in definition:
        return "time-dependent (needs a coordinate epoch)"
    if definition.strip().startswith("proj=noop"):
        return "null transformation"
    return None


@dataclass(frozen=True)
class HorizontalTransform:
    """A resolved transformation from an input CRS to the internal frame."""

    source_crs: str
    source_name: str
    target_name: str
    operation: str
    """Description of the PROJ operation, or "none" for an equivalent frame."""
    accuracy_m: float | None
    """Accuracy PROJ states for the operation; 0 for an equivalent frame."""
    unavailable: tuple[str, ...] = ()
    """Operations PROJ knows but cannot run here (for example missing grids)."""
    _transformer: Transformer | None = field(default=None, repr=False, compare=False)

    @property
    def is_identity(self) -> bool:
        return self._transformer is None

    def transform(
        self,
        lat_rad: npt.ArrayLike,
        lon_rad: npt.ArrayLike,
        height_m: npt.ArrayLike,
    ) -> tuple[FloatArray, FloatArray, FloatArray]:
        """Transform positions; heights are ellipsoidal in the source and result.

        For an orthometric height, pass height 0 and add the geoid separately:
        the horizontal result does not depend on the input height to within
        the transformation's accuracy.
        """
        lat, lon, height = np.broadcast_arrays(
            *(np.asarray(v, dtype=np.float64) for v in (lat_rad, lon_rad, height_m))
        )
        if self._transformer is None:
            return lat.copy(), lon.copy(), height.copy()
        try:
            x, y, z = self._transformer.transform(
                np.degrees(lon), np.degrees(lat), height, errcheck=True
            )
        except ProjError as exc:
            raise DatumError(f"transformation from {self.source_crs} failed: {exc}") from exc
        return (
            np.radians(np.asarray(y, dtype=np.float64)),
            np.radians(np.asarray(x, dtype=np.float64)),
            np.asarray(z, dtype=np.float64),
        )

    def inverse(
        self, lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike
    ) -> tuple[FloatArray, FloatArray]:
        """Internal-frame latitude and longitude back to the source CRS (radians).

        Used to look up data held in the source CRS, such as a DEM. Heights
        are not transformed: the horizontal result does not depend on them to
        within the transformation's accuracy (see :meth:`transform`).
        """
        lat, lon = np.broadcast_arrays(
            np.asarray(lat_rad, dtype=np.float64), np.asarray(lon_rad, dtype=np.float64)
        )
        if self._transformer is None:
            return lat.copy(), lon.copy()
        try:
            x, y, _ = self._transformer.transform(
                np.degrees(lon),
                np.degrees(lat),
                np.zeros_like(lat),
                direction=pyproj.enums.TransformDirection.INVERSE,
                errcheck=True,
            )
        except ProjError as exc:
            raise DatumError(f"transformation to {self.source_crs} failed: {exc}") from exc
        return (
            np.radians(np.asarray(y, dtype=np.float64)),
            np.radians(np.asarray(x, dtype=np.float64)),
        )


def resolve_horizontal(code: str) -> HorizontalTransform:
    """Choose how coordinates in CRS ``code`` reach the internal frame.

    Raises :class:`DatumError` if the CRS is unknown, not geographic, or has no
    usable transformation (see the module docstring).
    """
    crs = _parse_crs(code)
    if _datum_id(crs) in _EQUIVALENT_DATUMS:
        return HorizontalTransform(
            source_crs=code,
            source_name=crs.name,
            target_name=crs.name,
            operation="none (frame treated as equivalent to WGS 84)",
            accuracy_m=0.0,
        )
    source = crs.to_3d()
    best: tuple[float, int, Transformer, str] | None = None
    rejected: list[str] = []
    unavailable: list[str] = []
    for order, target_code in enumerate(_EQUIVALENT_TARGETS):
        target = CRS.from_user_input(target_code)
        group = TransformerGroup(source, target, always_xy=True, allow_ballpark=False)
        unavailable.extend(op.name for op in group.unavailable_operations)
        for transformer in group.transformers:
            reason = _usable(transformer)
            if reason is not None:
                rejected.append(f"{transformer.description}: {reason}")
                continue
            accuracy = float(transformer.accuracy)
            if best is None or (accuracy, order) < (best[0], best[1]):
                best = (accuracy, order, transformer, target.name)
    if best is None:
        detail = "; ".join(rejected[:5]) or "PROJ knows no transformation"
        raise DatumError(
            f"no usable transformation from {code!r} ({crs.name}) to WGS 84, GDA2020 or "
            f"ITRF2014 ({detail}); transform the data to one of those frames first"
        )
    accuracy, _, transformer, target_name = best
    return HorizontalTransform(
        source_crs=code,
        source_name=crs.name,
        target_name=target_name,
        operation=transformer.description,
        accuracy_m=accuracy,
        unavailable=tuple(sorted(set(unavailable))),
        _transformer=transformer,
    )


@dataclass(frozen=True)
class GeoidGrid:
    """A geoid undulation grid read through PROJ (GTX or GeoTIFF).

    ``undulation_m`` returns N at a position; heights convert with h = H + N
    (design doc section 4.3). Positions outside the grid raise
    :class:`DatumError`; nothing is extrapolated or assumed.
    """

    path: Path
    datum: str

    @cached_property
    def _transformer(self) -> Transformer:
        text = str(self.path)
        if '"' in text:
            raise DatumError(f"geoid grid path must not contain a double quote: {text!r}")
        if not self.path.is_file():
            raise DatumError(f"geoid grid for {self.datum!r} not found: {self.path}")
        # The path is quoted so that spaces and non-ASCII characters survive
        # PROJ's string parsing. +multiplier=1 makes the forward step h = H + N.
        pipeline = f'+proj=vgridshift +grids="{text}" +multiplier=1'
        try:
            return Transformer.from_pipeline(pipeline)
        except ProjError as exc:
            raise DatumError(
                f"cannot open geoid grid {self.path} for {self.datum!r}: {exc}"
            ) from exc

    def undulation_m(self, lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike) -> FloatArray:
        """Geoid undulation N (metres, positive when the geoid is above the ellipsoid)."""
        lat, lon = np.broadcast_arrays(
            np.asarray(lat_rad, dtype=np.float64), np.asarray(lon_rad, dtype=np.float64)
        )
        zero = np.zeros_like(lat)
        try:
            _, _, n = self._transformer.transform(
                np.degrees(lon), np.degrees(lat), zero, errcheck=True
            )
        except ProjError as exc:
            raise DatumError(
                f"position outside geoid grid {self.path} for {self.datum!r}: {exc}"
            ) from exc
        return np.asarray(n, dtype=np.float64)

    def orthometric_to_ellipsoidal(
        self, lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike, orthometric_m: npt.ArrayLike
    ) -> FloatArray:
        """h = H + N."""
        return np.asarray(orthometric_m, dtype=np.float64) + self.undulation_m(lat_rad, lon_rad)

    def ellipsoidal_to_orthometric(
        self, lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike, ellipsoidal_m: npt.ArrayLike
    ) -> FloatArray:
        """H = h - N, with the same grid (design doc 4.3: models that need H)."""
        return np.asarray(ellipsoidal_m, dtype=np.float64) - self.undulation_m(lat_rad, lon_rad)


@dataclass(frozen=True)
class PositionConverter:
    """Converts positions in a declared CRS and height datum to the internal frame.

    The result is WGS 84 latitude and longitude in radians and ellipsoidal
    height in metres.
    """

    horizontal: HorizontalTransform
    height_datum: str
    geoid: GeoidGrid | None

    def convert(
        self, lat_rad: npt.ArrayLike, lon_rad: npt.ArrayLike, height_m: npt.ArrayLike
    ) -> tuple[FloatArray, FloatArray, FloatArray]:
        if self.geoid is None:
            return self.horizontal.transform(lat_rad, lon_rad, height_m)
        zero = np.zeros_like(np.asarray(height_m, dtype=np.float64))
        lat, lon, _ = self.horizontal.transform(lat_rad, lon_rad, zero)
        return lat, lon, self.geoid.orthometric_to_ellipsoidal(lat, lon, height_m)

    def describe(self) -> dict[str, object]:
        """Provenance for the run manifest."""
        return {
            "source_crs": self.horizontal.source_crs,
            "source_crs_name": self.horizontal.source_name,
            "target_frame": self.horizontal.target_name,
            "operation": self.horizontal.operation,
            "operation_accuracy_m": self.horizontal.accuracy_m,
            "height_datum": self.height_datum,
            "geoid_grid": str(self.geoid.path) if self.geoid else None,
        }


def position_converter(
    crs: str, height_datum: str, geoid_grids: Mapping[str, Path]
) -> PositionConverter:
    """Build the converter for a declared CRS and height datum.

    ``geoid_grids`` maps orthometric datum names to grid files (scenario
    ``environment.geoid_grids``). Raises :class:`DatumError` when the
    combination cannot be converted.
    """
    horizontal = resolve_horizontal(crs)
    if height_datum == WGS84_ELLIPSOIDAL:
        if not horizontal.is_identity:
            raise DatumError(
                f"height_datum {WGS84_ELLIPSOIDAL!r} needs a WGS 84-equivalent CRS, but the CRS "
                f"is {crs!r} ({horizontal.source_name}); use {ELLIPSOIDAL!r} for heights above "
                "that CRS's ellipsoid"
            )
        return PositionConverter(horizontal, height_datum, None)
    if height_datum == ELLIPSOIDAL:
        return PositionConverter(horizontal, height_datum, None)
    grid_path = geoid_grids.get(height_datum)
    if grid_path is None:
        raise DatumError(
            f"height_datum {height_datum!r} is orthometric and needs a geoid grid; add it to "
            "environment.geoid_grids"
        )
    return PositionConverter(horizontal, height_datum, GeoidGrid(grid_path, height_datum))
