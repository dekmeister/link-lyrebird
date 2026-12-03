"""What every export reads: a run folder, loaded and checked."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from link_lyrebird.results.run_folder import read_measured_steps, read_run, read_tracks
from link_lyrebird.results.table import ResultsTable
from link_lyrebird.timeline.leapseconds import LeapSecondError, LeapSecondTable
from link_lyrebird.timeline.timebase import datetime_to_gps_ns, gps_ns_to_utc_text

FloatArray = npt.NDArray[np.float64]


class ExportError(ValueError):
    """A run cannot be exported as asked; the message says why."""


@dataclass(frozen=True)
class RunData:
    """A run folder's results and manifest; tracks and measured values when first used."""

    folder: Path
    table: ResultsTable
    manifest: dict[str, Any]

    @property
    def run_id(self) -> str:
        return str(self.manifest["run_id"])

    @property
    def analysis_step_s(self) -> float:
        return float(self.manifest["timeline"]["analysis_step_s"])

    @cached_property
    def tracks(self) -> ResultsTable:
        return read_tracks(self.folder)

    @cached_property
    def measured(self) -> ResultsTable | None:
        return read_measured_steps(self.folder)

    @cached_property
    def links(self) -> list[dict[str, Any]]:
        return list(self.manifest["links"])

    @cached_property
    def platforms(self) -> dict[str, dict[str, Any]]:
        return {str(p["id"]): p for p in self.manifest["platforms"]}

    def link(self, link_id: str | None) -> dict[str, Any]:
        """The manifest record of a link; None means the run's only link."""
        ids = [str(record["id"]) for record in self.links]
        if link_id is None:
            if len(ids) != 1:
                raise ExportError(f"the run has several links; name one of {', '.join(ids)}")
            return self.links[0]
        if link_id not in ids:
            raise ExportError(f"no link {link_id!r} in the run (links: {', '.join(ids)})")
        return self.links[ids.index(link_id)]

    def rows(self, table: ResultsTable, key: str, value: str) -> slice:
        """The consecutive rows of ``table`` whose ``key`` column is ``value``."""
        where = np.flatnonzero(np.asarray(table.column(key).values, dtype=object) == value)
        if where.size == 0:
            raise ExportError(f"{self.folder}: no rows with {key} {value!r}")
        first, last = int(where[0]), int(where[-1]) + 1
        if last - first != where.size:  # pragma: no cover - a run stores them together
            raise ExportError(f"{self.folder}: the rows of {key} {value!r} are not consecutive")
        return slice(first, last)

    @cached_property
    def _clock(self) -> tuple[LeapSecondTable, int]:
        record = self.manifest["leap_seconds"]
        if "entries" not in record:
            raise ExportError(
                f"{self.folder}: the run was written before its leap-second table was stored; "
                "run it again"
            )
        table = LeapSecondTable(
            entries=tuple((date.fromisoformat(day), int(s)) for day, s in record["entries"]),
            expires=date.fromisoformat(record["expires"]),
            source=str(record["source"]),
            assume_none_after_expiry=bool(record["assume_none_after_expiry"]),
        )
        epoch = datetime.fromisoformat(str(self.manifest["scenario"]["epoch_utc"]))
        return table, datetime_to_gps_ns(epoch, table)

    @property
    def leap_seconds(self) -> LeapSecondTable:
        return self._clock[0]

    @property
    def epoch_gps_ns(self) -> int:
        return self._clock[1]

    def utc(self, time_s: float) -> str:
        """UTC label of an internal time; ExportError past the leap-second table's expiry."""
        table, epoch = self._clock
        try:
            return gps_ns_to_utc_text(epoch + round(time_s * 1e9), table)
        except LeapSecondError as exc:
            raise ExportError(f"cannot write UTC: {exc}") from exc

    def utc_or_blank(self, time_s: float) -> str:
        """As :meth:`utc`, but empty (missing) where UTC is not known (decision 0010)."""
        try:
            return self.utc(time_s)
        except ExportError:
            return ""


def load_run_data(folder: Path) -> RunData:
    """Open a run folder; every file is checked against the manifest's hash when read."""
    table, manifest = read_run(folder)
    return RunData(folder, table, manifest)


def floats(table: ResultsTable, name: str, rows: slice = slice(None)) -> FloatArray:
    return np.asarray(table.column(name).values[rows], dtype=np.float64)


def ints(table: ResultsTable, name: str, rows: slice = slice(None)) -> npt.NDArray[np.int64]:
    return np.asarray(table.column(name).values[rows], dtype=np.int64)


def flag_rows(table: ResultsTable, rows: slice = slice(None)) -> tuple[tuple[str, ...], ...]:
    values = table.column("flags").values[rows]
    assert isinstance(values, tuple)
    return values


def number(value: float) -> str:
    """A CSV cell: the shortest text that reads back exactly; missing is empty."""
    return "" if np.isnan(value) else repr(float(value))


def runs_of(states: Sequence[object]) -> list[tuple[int, int, object]]:
    """Maximal runs of equal values, as (first, last exclusive, value)."""
    out: list[tuple[int, int, object]] = []
    first = 0
    for i in range(1, len(states) + 1):
        if i == len(states) or states[i] != states[first]:
            out.append((first, i, states[first]))
            first = i
    return out


def write_new(path: Path, data: bytes) -> None:
    """Create ``path``; an existing file is never overwritten."""
    try:
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        raise ExportError(f"{path}: already exists; an export never overwrites a file") from None
    except OSError as exc:
        raise ExportError(f"{path}: {exc.strerror or exc}") from exc
