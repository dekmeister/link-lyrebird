"""Looking up internal-frame positions in a data file's own CRS (DEMs and buildings).

A DEM or building file stays in its own CRS. To find the value at a WGS 84
position, the position is taken to the file's geographic CRS with the datum
rules of design doc 4.2 (:func:`link_lyrebird.geometry.datum.resolve_horizontal`,
used in reverse), then projected by PROJ if the file's CRS is projected.
Distances are never computed in these coordinates (design doc 4.1); they are
used only to find pixels and to test whether a point is inside a footprint.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from pyproj import CRS, Transformer
from pyproj.enums import TransformDirection
from pyproj.exceptions import CRSError, ProjError

from link_lyrebird.geometry.datum import DatumError, HorizontalTransform, resolve_horizontal

FloatArray = npt.NDArray[np.float64]


class SourceCrsError(ValueError):
    """A file's CRS cannot be used; the message says why (the caller adds the file name)."""


@dataclass(frozen=True)
class SourceCrs:
    """A file's horizontal CRS and the way to reach it from the internal frame."""

    crs: CRS
    horizontal: HorizontalTransform
    to_projected: Transformer | None
    """Geographic -> projected, or None if the file's CRS is geographic."""

    @property
    def geographic(self) -> bool:
        return self.to_projected is None

    @property
    def name(self) -> str:
        return str(self.crs.name)

    def describe(self) -> str:
        return str(self.crs.to_string())

    def xy(self, lat_rad: FloatArray, lon_rad: FloatArray) -> tuple[FloatArray, FloatArray]:
        """(x, y) in the file's CRS: (lon, lat) in degrees if geographic, else easting, northing.

        Raises:
            SourceCrsError: PROJ cannot transform a point.
        """
        try:
            lat_src, lon_src = self.horizontal.inverse(lat_rad, lon_rad)
        except DatumError as exc:
            raise SourceCrsError(str(exc)) from exc
        lon_deg, lat_deg = np.degrees(lon_src), np.degrees(lat_src)
        if self.to_projected is None:
            return lon_deg, lat_deg
        try:
            x, y = self.to_projected.transform(lon_deg, lat_deg, errcheck=True)
        except ProjError as exc:
            raise SourceCrsError(f"cannot project a point: {exc}") from exc
        return np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)


def to_internal(source: SourceCrs, x: FloatArray, y: FloatArray) -> tuple[FloatArray, FloatArray]:
    """WGS 84 (latitude, longitude) in radians of points (x, y) in the file's CRS.

    The reverse of :meth:`SourceCrs.xy`. Raises SourceCrsError as it does.
    """
    lon_deg, lat_deg = x, y
    if source.to_projected is not None:
        try:
            lon_deg, lat_deg = source.to_projected.transform(
                x, y, direction=TransformDirection.INVERSE, errcheck=True
            )
        except ProjError as exc:
            raise SourceCrsError(f"cannot unproject a point: {exc}") from exc
    try:
        lat, lon, _ = source.horizontal.transform(
            np.radians(lat_deg), np.radians(lon_deg), np.zeros(np.shape(lat_deg))
        )
    except DatumError as exc:
        raise SourceCrsError(str(exc)) from exc
    return lat, lon


def source_crs(definition: str) -> SourceCrs:
    """Resolve a file's CRS (WKT or ``AUTH:CODE``).

    Raises:
        SourceCrsError: the CRS is not understood, is compound or vertical, has
            no geodetic datum, is projected in units other than metres, or has
            no usable transformation to WGS 84 (design doc 4.2).
    """
    try:
        crs = CRS.from_user_input(definition)
    except CRSError as exc:
        raise SourceCrsError(f"its CRS is not understood: {exc}") from exc
    if crs.is_compound or crs.is_vertical:
        raise SourceCrsError(
            "a compound or vertical CRS is not accepted; the vertical datum is declared in "
            "the scenario"
        )
    geodetic = crs.geodetic_crs
    if geodetic is None:
        raise SourceCrsError("its CRS has no geodetic datum")
    # An authority code keeps the datum's identifier, which WKT export can drop.
    authority = geodetic.to_authority()
    code = ":".join(authority) if authority else geodetic.to_wkt()
    try:
        horizontal = resolve_horizontal(code)
    except DatumError as exc:
        raise SourceCrsError(str(exc)) from exc
    if crs.is_geographic:
        return SourceCrs(crs, horizontal, None)
    units = {axis.unit_name for axis in crs.axis_info}
    if units != {"metre"}:
        raise SourceCrsError(f"projected CRS units are {sorted(units)}, not metres")
    return SourceCrs(crs, horizontal, Transformer.from_crs(geodetic, crs, always_xy=True))
