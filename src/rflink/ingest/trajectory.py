"""Trajectories in internal conventions, and the raw files they came from."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


class IngestError(ValueError):
    """A log cannot be read; the message names the file and, where known, the line."""


@dataclass(frozen=True)
class RawSource:
    """A raw input file, identified by its content (design doc section 13: input hashes)."""

    path: Path
    sha256: str
    size_bytes: int


def read_raw(path: Path) -> tuple[bytes, RawSource]:
    """Read a raw input file once, without modifying it, and hash exactly what was read.

    The file is opened read-only. Parsing the returned bytes (rather than
    opening the file again) guarantees the hash describes the data used.
    """
    try:
        with path.open("rb") as handle:
            data = handle.read()
    except OSError as exc:
        raise IngestError(f"{path}: cannot read: {exc.strerror or exc}") from exc
    return data, RawSource(path=path, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data))


@dataclass(frozen=True)
class Trajectory:
    """Samples of one platform's position and attitude, in internal conventions.

    - ``time_s``: seconds from the scenario epoch, strictly increasing.
    - ``gps_ns``: the same instants as exact GPS-scale nanoseconds.
    - ``ecef_m``: reference-point positions in WGS 84 ECEF (N, 3); a row of
      NaN where the log has no position.
    - ``attitude_xyzw``: body-to-NED quaternions (N, 4), w >= 0; a row of NaN
      where the log has no attitude; ``None`` if the log has no attitude at all.
    """

    platform_id: str
    time_s: FloatArray
    gps_ns: IntArray
    ecef_m: FloatArray
    attitude_xyzw: FloatArray | None
    source: RawSource
    provenance: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        n = self.time_s.shape[0]
        if self.ecef_m.shape != (n, 3) or self.gps_ns.shape != (n,):
            raise ValueError("trajectory arrays must have one row per sample")
        if self.attitude_xyzw is not None and self.attitude_xyzw.shape != (n, 4):
            raise ValueError("trajectory attitude must have one row per sample")
        if n and np.any(np.diff(self.gps_ns) <= 0):
            raise ValueError("trajectory times must be strictly increasing")

    def __len__(self) -> int:
        return int(self.time_s.shape[0])
