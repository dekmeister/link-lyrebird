"""Stored path profiles (design doc 13.1; decision 0024).

``profiles.parquet`` holds, for every link whose model uses terrain, the full
profile the model was given at each analysis step: one row per profile point.
A step with no antenna position has no rows. The ray, the Earth's bulge and the
first Fresnel radius are stored too, so a viewer has nothing to compute.

A long run has tens of millions of points, so they are never held together: each
chunk of the run is appended as one row group to a spool file, which
:func:`link_lyrebird.results.run_folder.write_run` moves into the run folder.
The chunks do not depend on the number of processes, so neither do the bytes.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

import numpy as np
import numpy.typing as npt

from link_lyrebird.results.table import Column, Kind, ResultsTable

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]

PROFILE_COLUMNS: dict[str, str] = {
    "link_id": "link identifier from the scenario",
    "step": "analysis step index k; the profile is that of the step centre T_k",
    "point": "point number along the path, 0 at the transmit end",
    "distance_m": "WGS 84 geodesic distance from the transmit antenna's ground point",
    "lat_rad": "WGS 84 latitude",
    "lon_rad": "WGS 84 longitude",
    "terrain_m": "DEM height above the WGS 84 ellipsoid; null where the DEM has none",
    "height_m": "height with buildings merged, above the WGS 84 ellipsoid",
    "bulge_m": "height of the k-factor Earth's bulge, d1 d2 / (2 k R1); add it to a height to "
    "compare with ray_height_m (design doc 7.3)",
    "ray_height_m": "the direct ray: the straight line between the antennas' ellipsoidal heights",
    "fresnel_radius_m": "first Fresnel radius, sqrt(lambda d1 d2 / (d1 + d2))",
    "building": "1 where a building sets height_m, else 0",
}
_INTEGERS = ("step", "point", "building")
_FLOATS = tuple(n for n in PROFILE_COLUMNS if n != "link_id" and n not in _INTEGERS)


@dataclass(frozen=True)
class ProfileRows:
    """Profile points of one link over consecutive steps: column name -> values."""

    link_id: str
    values: dict[str, npt.NDArray[np.generic]]

    @staticmethod
    def join(link_id: str, parts: list[dict[str, npt.NDArray[np.generic]]]) -> ProfileRows | None:
        if not parts:
            return None
        return ProfileRows(
            link_id, {name: np.concatenate([p[name] for p in parts]) for name in parts[0]}
        )


def _pyarrow() -> tuple[Any, Any]:
    return importlib.import_module("pyarrow"), importlib.import_module("pyarrow.parquet")


def _schema() -> Any:
    pa, _ = _pyarrow()

    def kind(name: str) -> Any:
        if name == "link_id":
            return pa.string()
        return pa.int64() if name in _INTEGERS else pa.float64()

    return pa.schema(
        [
            pa.field(name, kind(name), metadata={b"description": text.encode()})
            for name, text in PROFILE_COLUMNS.items()
        ]
    )


class ProfileSpool:
    """Writes profiles to a new file ``path`` as a run is computed.

    Use as a context manager: the file is removed if the block fails, and
    otherwise left for ``write_run`` once :meth:`finish` has named the run.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.rows = 0
        self._writer: Any = None
        self._file: Any = None

    def __enter__(self) -> ProfileSpool:
        _, pq = _pyarrow()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self.path.open("xb")
        self._writer = pq.ParquetWriter(
            self._file, _schema(), compression="zstd", use_dictionary=False, write_statistics=True
        )
        return self

    def append(self, part: ProfileRows) -> None:
        pa, _ = _pyarrow()
        size = len(part.values["step"])
        arrays = [pa.repeat(part.link_id, size)]
        for name in PROFILE_COLUMNS:
            if name in _INTEGERS:
                arrays.append(pa.array(np.asarray(part.values[name], dtype=np.int64)))
            elif name != "link_id":
                values = np.asarray(part.values[name], dtype=np.float64)
                arrays.append(pa.array(values, mask=np.isnan(values)))
        self._writer.write_table(
            pa.Table.from_arrays(arrays, schema=_schema()), row_group_size=max(size, 1)
        )
        self.rows += size

    def finish(self, run_id: str) -> None:
        self._writer.add_key_value_metadata({"lyrebird_run_id": run_id})
        self._close()

    def _close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            self._file.close()
            self._writer = None

    def discard(self) -> None:
        self._close()
        self.path.unlink(missing_ok=True)

    def __exit__(
        self,
        kind: type[BaseException] | None,
        value: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if kind is not None:
            self.discard()


def read_profile_step(path: Path, link_id: str, step: int) -> ResultsTable:
    """One link's stored profile at one step; no rows if it has none.

    Row-group statistics limit the read to the chunk that holds the step.
    """
    _, pq = _pyarrow()
    arrow = pq.read_table(path, filters=[("link_id", "==", link_id), ("step", "==", step)])
    columns = []
    for name, text in PROFILE_COLUMNS.items():
        data = arrow.column(name)
        if name == "link_id":
            ids = np.array(data.to_pylist(), dtype=object)
            columns.append(Column(name, Kind.STRING, ids, text))
        elif name in _INTEGERS:
            ints = np.asarray(data.to_numpy(), dtype=np.int64)
            columns.append(Column(name, Kind.INT64, ints, text))
        else:
            floats = np.asarray(data.to_numpy(), dtype=np.float64)
            columns.append(Column(name, Kind.FLOAT64, floats, text))
    return ResultsTable(tuple(columns))
