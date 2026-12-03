"""The run API: stored values of one run folder as JSON (design doc 12.1; decision 0024).

Every number is the stored one, in its stored unit (angles in radians), found by
its column name. Nothing is interpolated, averaged or converted. A missing value
is null. JSON has no infinity, so minus infinity (a real null in a pattern) is
the text ``"-inf"``.

- ``runs``: ``runs`` is null here; the start page's server lists them.
- ``run``: the manifest, byte for byte.
- ``series?link=&from_s=&to_s=&max_points=``: the plotted series of a link over a
  time range. If the range holds at most ``max_points`` steps, every step;
  otherwise the finest stored envelope level that fits, whose bins may reach past
  the range. ``level`` says which (null for steps). Measured values come the same
  way; a run written before their envelopes were stored has them for steps only.
- ``budget?link=&time=``: every stored column of the step nearest ``time``.
- ``profile?link=&time=``: the stored path profile of that step.
- ``czml``: the CZML export.

For the viewer, made by the core from the run folder (``results.display``; decision 0025):

- ``display?link=&time=&statistic=``: the signed budget rows of a step, its margin
  state and its flag intervals. ``statistic`` is ``worst`` (default) or ``best``.
- ``term?link=&key=&statistic=&from_s=&to_s=&max_points=``: one budget row over
  time, signed, as the lowest and highest value of each step or envelope bin.
- ``flags``: every flag interval of the run.
- ``summary?link=``: margin states, outages and totals, from the worst margin.
- ``platforms?time=``: each platform's stored position and attitude at a step, and
  each link's azimuth, elevation and range between its antennas.
- ``tracks?platform=``: the stored positions of one moving platform.
- ``tiles``: whether the display tiles were made from the DEM the run used.
- ``patterns?antenna=`` and ``buildings``: the stored display tables. ``columns`` is
  null, with the reason, where the run has none.

``time`` is ``12.5 s`` from the epoch or a UTC instant ending in Z. A response
to a time names the step used and its time. ``link`` may be left out if the run
has one link.
"""

from __future__ import annotations

import importlib
import json
import math
import threading
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import asdict
from functools import cached_property
from http import HTTPStatus
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from link_lyrebird.results.display import (
    STATISTICS,
    FlagInterval,
    antenna_ecef,
    budget_rows,
    flag_intervals,
    link_summary,
    look_from,
    margin_state,
    marginal_limit_db,
    mean_rows,
    platform_pose,
    profile_drawing,
    term_column,
)
from link_lyrebird.results.envelopes import SERIES, TERMS, primary_excess_db
from link_lyrebird.results.exports.budget import nearest_step, requested_time_s
from link_lyrebird.results.exports.czml import czml_text
from link_lyrebird.results.exports.data import ExportError, RunData, load_run_data
from link_lyrebird.results.profiles import read_profile_step
from link_lyrebird.results.run_folder import (
    ENVELOPES_FILE,
    MANIFEST_FILE,
    MEASURED_FILE,
    PROFILES_FILE,
    RESULTS_FILE,
    RunFolderError,
    read_display_table,
    read_envelopes,
    verify_run,
)
from link_lyrebird.results.table import ResultsTable
from link_lyrebird.server.http import Response, error

Query = dict[str, list[str]]
CACHE_BYTES = 256 * 1024 * 1024
"""Most memory the decoded row groups may take (at least one is kept)."""
DEFAULT_MAX_POINTS = 2000
MAX_POINTS = 20_000


NOT_STORED = "not stored in this run"


class RequestError(ValueError):
    """The request cannot be answered as asked."""


def json_value(value: object) -> object:
    """A stored value as JSON: NaN (missing) is null and infinities are text."""
    if isinstance(value, float) and not math.isfinite(value):
        return None if math.isnan(value) else repr(value)
    return value


def _list(values: Iterable[object]) -> list[object]:
    return [json_value(v) for v in values]


def _floats(values: Iterable[object]) -> npt.NDArray[np.float64]:
    """Values of a JSON list as floats: null is NaN and ``"-inf"`` is minus infinity."""
    return np.array([math.nan if v is None else float(v) for v in values], dtype=np.float64)  # type: ignore[arg-type]


def _clean(value: object) -> object:
    if isinstance(value, dict):
        return {key: _clean(v) for key, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    return json_value(value)


def _reply(value: object) -> Response:
    text = json.dumps(_clean(value), allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    return Response((text + "\n").encode())


class ParquetRows:
    """Rows of a results file by number, keeping recently used row groups decoded."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._pa: Any = importlib.import_module("pyarrow")
        self._pq: Any = importlib.import_module("pyarrow.parquet")
        self._lock = threading.Lock()
        self._groups: OrderedDict[int, Any] = OrderedDict()
        footer = self._pq.read_metadata(path)
        sizes = [footer.row_group(i).num_rows for i in range(footer.num_row_groups)]
        self._starts = np.concatenate([[0], np.cumsum(sizes)]).astype(int).tolist()

    @property
    def rows(self) -> int:
        return int(self._starts[-1])

    def _group(self, index: int) -> Any:
        with self._lock:
            table = self._groups.get(index)
            if table is None:
                with self._pq.ParquetFile(self._path) as file:
                    table = file.read_row_group(index)
                self._groups[index] = table
            self._groups.move_to_end(index)
            while len(self._groups) > 1 and (
                sum(t.nbytes for t in self._groups.values()) > CACHE_BYTES
            ):
                self._groups.popitem(last=False)
            return table

    def read(self, first: int, last: int, names: list[str] | None = None) -> dict[str, list[Any]]:
        """Columns of rows [first, last)."""
        parts = []
        for index, start in enumerate(self._starts[:-1]):
            low, high = max(first, start), min(last, self._starts[index + 1])
            if low < high:
                group = self._group(index)
                part = group if names is None else group.select(names)
                parts.append(part.slice(low - start, high - low))
        table = self._pa.concat_tables(parts)
        return {name: _list(table.column(name).to_pylist()) for name in table.column_names}


class RunApi:
    """Answers the paths in the module docstring for one run folder.

    Every data file is checked against the manifest's hashes when this is made.
    """

    def __init__(self, folder: Path, tiles: Path | None = None) -> None:
        self.folder = folder
        self.tiles = tiles
        manifest: dict[str, Any] = dict(verify_run(folder))
        # A run's links and clock, without loading its results table.
        self.run = RunData(folder, ResultsTable(()), manifest)
        self.results = ParquetRows(folder / RESULTS_FILE)
        self.steps = int(manifest["timeline"]["analysis_steps"])
        if self.results.rows != self.steps * len(self.run.links):
            raise RunFolderError(f"{folder}: {RESULTS_FILE} does not hold every step of every link")
        # Every link has the same steps, stored together in the manifest's link order.
        self.time_s: npt.NDArray[np.float64] = np.array(
            self.results.read(0, self.steps, ["time_s"])["time_s"], dtype=np.float64
        )
        self.measured = (
            ParquetRows(folder / MEASURED_FILE) if manifest.get("measured") is not None else None
        )
        self._lock = threading.Lock()

    @cached_property
    def _envelopes(self) -> ResultsTable:
        return read_envelopes(self.folder)

    @cached_property
    def _czml(self) -> bytes:
        # The exporter needs the whole run in memory; only this request pays for it.
        return czml_text(load_run_data(self.folder)).encode()

    def __call__(self, path: str, query: Query) -> Response:
        try:
            if path == "run":
                return Response((self.folder / MANIFEST_FILE).read_bytes())
            if path == "runs":
                return _reply({"folder": None, "runs": None})  # this server has one run
            if path == "czml":
                with self._lock:
                    return Response(self._czml)
            handler = {
                "series": self._series,
                "budget": self._budget,
                "profile": self._profile,
                "display": self._display,
                "term": self._term,
                "flags": self._flags,
                "summary": self._summary,
                "platforms": self._platforms,
                "patterns": self._patterns,
                "buildings": self._buildings,
                "tiles": self._tiles,
                "tracks": self._tracks,
            }.get(path)
            if handler is None:
                return error(HTTPStatus.NOT_FOUND, f"no such resource: /api/{path}")
            return _reply(handler({key: values[-1] for key, values in query.items()}))
        except (RequestError, ExportError) as exc:
            return error(HTTPStatus.BAD_REQUEST, str(exc))
        except RunFolderError as exc:
            return error(HTTPStatus.CONFLICT, str(exc))

    def _link(self, query: dict[str, str]) -> tuple[str, int]:
        """The link's id and its first row in the results file."""
        link = self.run.link(query.get("link"))
        return str(link["id"]), self.run.links.index(link) * self.steps

    def _step(self, query: dict[str, str]) -> tuple[dict[str, object], int]:
        """What a response says about its step, and the step's position in the run."""
        if "time" not in query:
            raise RequestError("time is required, for example time=12.5 s")
        wanted_s = requested_time_s(self.run, query["time"])
        i = nearest_step(self.time_s, self.run.analysis_step_s, wanted_s)
        step = self.results.read(i, i + 1, ["step"])["step"][0]
        return {
            "run_id": self.run.run_id,
            "requested_time": query["time"],
            "requested_time_s": wanted_s,
            "step": step,
            "step_time_s": float(self.time_s[i]),
            "step_time_utc": self.run.utc_or_blank(float(self.time_s[i])) or None,
        }, i

    def _budget(self, query: dict[str, str]) -> object:
        link_id, first = self._link(query)
        about, i = self._step(query)
        row = self.results.read(first + i, first + i + 1)
        return {**about, "link_id": link_id, "columns": {k: v[0] for k, v in row.items()}}

    def _profile(self, query: dict[str, str]) -> object:
        link_id, first = self._link(query)
        about, i = self._step(query)
        columns = None
        if "profiles" in self.run.manifest:
            step = about["step"]
            assert isinstance(step, int)
            table = read_profile_step(self.folder / PROFILES_FILE, link_id, step)
            if table.rows:
                columns = {
                    c.name: _list(np.asarray(c.values).tolist())
                    for c in table.columns
                    if c.name not in ("link_id", "step")
                }
        why = None if columns else "no profile is stored for this link at this step"
        row = self.results.read(first + i, first + i + 1)
        return {
            **about,
            "link_id": link_id,
            "columns": columns,
            "why_missing": why,
            "drawing": None if columns is None else profile_drawing(columns),
            "bullington_distance_m": row.get("bullington_distance_m", [None])[0],
            "bullington_nu": row.get("bullington_nu", [None])[0],
            "clearance_m": row["clearance_m"][0],
            "fresnel_radius_m": row["fresnel_radius_m"][0],
            "additive_loss_db": row["additive_loss_db"][0],
        }

    def _range(self, query: dict[str, str]) -> tuple[float, float, int, int, int]:
        """(from_s, to_s, max_points, first step, last step + 1) of a request."""
        try:
            low_s = float(query.get("from_s", self.time_s[0]))
            high_s = float(query.get("to_s", self.time_s[-1]))
            most = int(query.get("max_points", DEFAULT_MAX_POINTS))
        except ValueError as exc:
            raise RequestError(f"from_s, to_s and max_points must be numbers: {exc}") from exc
        if not 1 <= most <= MAX_POINTS:
            raise RequestError(f"max_points must be 1 to {MAX_POINTS}, got {most}")
        if not low_s <= high_s:
            raise RequestError(f"from_s ({low_s}) must not be after to_s ({high_s})")
        first = int(np.searchsorted(self.time_s, low_s, side="left"))
        last = int(np.searchsorted(self.time_s, high_s, side="right"))
        return low_s, high_s, most, first, last

    def _series(self, query: dict[str, str]) -> object:
        link_id, offset = self._link(query)
        low_s, high_s, most, first, last = self._range(query)
        reply: dict[str, object] = {
            "run_id": self.run.run_id,
            "link_id": link_id,
            "from_s": low_s,
            "to_s": high_s,
            "level": None,
            "measured": None,
        }
        if last - first <= most:
            names = ["step", "time_s", *("_".join(s) for s in SERIES), "flags"]
            if first == last:
                return {**reply, "columns": {name: [] for name in names}}
            reply["columns"] = self.results.read(offset + first, offset + last, names)
            reply["measured"] = self._measured(link_id, first, last)
            return reply
        level, columns = self._envelope(link_id, low_s, high_s, most)
        measured = {
            name: columns.pop(name) for name in list(columns) if name.startswith("measured_")
        }
        for stem, unit in TERMS:
            columns.pop(f"{stem}_low_{unit}", None)
            columns.pop(f"{stem}_high_{unit}", None)
        linked = self.run.link(link_id).get("measured") is not None
        if measured and linked:
            reply["measured"] = measured
        return {**reply, "level": level, "columns": columns}

    def _statistic(self, query: dict[str, str]) -> str:
        statistic = query.get("statistic", "worst")
        if statistic not in STATISTICS:
            raise RequestError(f"statistic must be {' or '.join(STATISTICS)}, got {statistic!r}")
        return statistic

    def _display(self, query: dict[str, str]) -> object:
        link_id, first = self._link(query)
        statistic = self._statistic(query)
        about, i = self._step(query)
        row = {k: v[0] for k, v in self.results.read(first + i, first + i + 1).items()}
        link = self.run.link(link_id)
        limit = marginal_limit_db(link)
        worst = row["margin_min_db"]
        time_s = float(self.time_s[i])
        return {
            **about,
            "link_id": link_id,
            "statistic": statistic,
            "sample_time_s": row[f"time_at_{STATISTICS[statistic]}_s"],
            "window_s": self.run.analysis_step_s,
            "samples": row["samples"],
            "rows": [asdict(r) for r in budget_rows(row, link, statistic)],
            "mean": mean_rows(row),
            "state": margin_state(math.nan if worst is None else float(worst), limit),
            "marginal_margin_db": limit,
            # Towards the other antenna, in each antenna's own frame, at the same sample.
            "directions": {
                end: {
                    "theta_rad": row[f"{end}_theta_at_{STATISTICS[statistic]}_rad"],
                    "phi_rad": row[f"{end}_phi_at_{STATISTICS[statistic]}_rad"],
                    "gain_dbi": row[f"{end}_gain_at_{STATISTICS[statistic]}_dbi"],
                }
                for end in ("tx", "rx")
            },
            "flags": [
                asdict(f)
                for f in self._flag_intervals
                if f.link_id == link_id and f.start_s <= time_s < f.end_s
            ],
        }

    def _term(self, query: dict[str, str]) -> object:
        link_id, offset = self._link(query)
        statistic, key = self._statistic(query), query.get("key", "")
        try:
            stem, unit, sign = term_column(key, statistic)
        except KeyError:
            raise RequestError(f"no budget row {key!r} has a series") from None
        low_s, high_s, most, first, last = self._range(query)
        reply: dict[str, object] = {
            "run_id": self.run.run_id,
            "link_id": link_id,
            "key": key,
            "statistic": statistic,
            "unit": {"dbm": "dBm", "dbi": "dBi", "db": "dB"}[unit],
            "level": None,
            "why_missing": None,
        }
        if last - first <= most:
            names = ["time_s"]
            names += (
                ["model_excess_db", "additive_loss_db"]
                if stem == "primary_excess"
                else [f"{stem}_{unit}"]
            )
            rows = self.results.read(offset + first, offset + last, names) if last > first else {}
            stored = [_floats(rows.get(name, [])) for name in names]
            values = primary_excess_db(*stored[1:]) if len(stored) == 3 else stored[1]
            shown = (sign * values + 0.0).tolist()
            times = stored[0].tolist()
            columns = {"time_first_s": times, "time_last_s": times, "low": shown, "high": shown}
            return {**reply, "columns": {**columns, "missing_steps": np.isnan(values).astype(int)
                                         .tolist()}}  # fmt: skip
        level, found = self._envelope(link_id, low_s, high_s, most)
        if f"{stem}_low_{unit}" not in found:
            return {**reply, "columns": None, "why_missing": NOT_STORED}
        ends = [
            (sign * _floats(found[f"{stem}_{end}_{unit}"]) + 0.0).tolist()
            for end in ("low", "high")
        ]
        if sign < 0:
            ends.reverse()  # the largest loss is the lowest contribution
        return {
            **reply,
            "level": level,
            "columns": {
                "time_first_s": found["time_first_s"],
                "time_last_s": found["time_last_s"],
                "low": ends[0],
                "high": ends[1],
                "missing_steps": found["missing_steps"],
            },
        }

    @cached_property
    def _flag_intervals(self) -> list[FlagInterval]:
        links = []
        for n, link in enumerate(self.run.links):
            first = n * self.steps
            rows = self.results.read(first, first + self.steps, ["step", "flags"])
            shared: dict[tuple[str, ...], tuple[str, ...]] = {}
            flags = tuple(shared.setdefault(tuple(f), tuple(f)) for f in rows["flags"])
            links.append((str(link["id"]), np.array(rows["step"], dtype=np.int64), flags))
        return flag_intervals(links, self.run.analysis_step_s, self.run.manifest["flags"])

    def _flags(self, query: dict[str, str]) -> object:
        return {"run_id": self.run.run_id, "flags": [asdict(f) for f in self._flag_intervals]}

    def _summary(self, query: dict[str, str]) -> object:
        link_id, first = self._link(query)
        rows = self.results.read(first, first + self.steps, ["step", "margin_min_db"])
        summary = link_summary(
            np.array(rows["step"], dtype=np.int64),
            _floats(rows["margin_min_db"]),
            self.run.analysis_step_s,
            marginal_limit_db(self.run.link(link_id)),
        )
        return {"run_id": self.run.run_id, "link_id": link_id, "statistic": "worst", **summary}

    def _platforms(self, query: dict[str, str]) -> object:
        about, _ = self._step(query)
        rows: dict[str, dict[str, Any]] = {}
        if "tracks" in self.run.manifest:
            tracks = self.run.tracks
            at = np.flatnonzero(np.asarray(tracks.column("step").values) == about["step"])
            for i in at.tolist():
                row = {c.name: c.values[i] for c in tracks.columns}
                rows[str(row["platform_id"])] = row
        poses = {
            name: platform_pose(record, rows.get(name))
            for name, record in self.run.platforms.items()
            if record["kind"] == "fixed" or name in rows
        }
        # Both are at the step's centre; a budget's terms are at its worst or best sample.
        looks: dict[str, object] = {}
        for link in self.run.links:
            ends = [str(link[end]).split("/", 1) for end in ("tx", "rx")]
            if all(platform in poses for platform, _ in ends):
                tx, rx = (antenna_ecef(self.run.platforms[p], a, poses[p]) for p, a in ends)
                looks[str(link["id"])] = {
                    "from_tx": look_from(tx, rx),
                    "from_rx": look_from(rx, tx),
                }
        return {
            **about,
            "platforms": {
                name: {"kind": self.run.platforms[name]["kind"], **pose}
                for name, pose in poses.items()
            },
            "looks": looks,
            "height_reference": "WGS 84 ellipsoid",
        }

    def _tracks(self, query: dict[str, str]) -> object:
        name = query.get("platform", "")
        record = self.run.platforms.get(name)
        if record is None:
            raise RequestError(f"no platform {name!r} in the run")
        if record["kind"] == "fixed" or "tracks" not in self.run.manifest:
            return {"run_id": self.run.run_id, "columns": None, "why_missing": "no stored track"}
        rows = self.run.rows(self.run.tracks, "platform_id", name)
        names = ("time_s", "lat_rad", "lon_rad", "height_m")
        return {
            "run_id": self.run.run_id,
            "columns": {
                n: np.asarray(self.run.tracks.column(n).values[rows]).tolist() for n in names
            },
            "why_missing": None,
        }

    def _stored(self, key: str, where: tuple[str, str] | None = None) -> object:
        table = read_display_table(self.folder, key)
        if table is None:
            why = "this run has no buildings, or was written before they were stored"
            return {
                "run_id": self.run.run_id,
                "columns": None,
                "why_missing": why if key == "buildings" else NOT_STORED,
            }
        keep = np.arange(table.rows)
        if where is not None:
            name, value = where
            keep = np.flatnonzero(np.asarray(table.column(name).values, dtype=object) == value)
            if keep.size == 0:
                raise RequestError(f"no {name} {value!r} in {key}")
        return {
            "run_id": self.run.run_id,
            "columns": {
                c.name: np.asarray(c.values)[keep].tolist()
                for c in table.columns
                if where is None or c.name != where[0]
            },
            "why_missing": None,
        }

    def _patterns(self, query: dict[str, str]) -> object:
        if "antenna" not in query:
            raise RequestError("antenna is required, for example antenna=uav1/ant")
        return self._stored("patterns", ("antenna", query["antenna"]))

    def _buildings(self, query: dict[str, str]) -> object:
        return self._stored("buildings")

    def _tiles(self, query: dict[str, str]) -> object:
        """``same_dem`` is null where there is nothing to compare."""
        used = [f["sha256"] for f in self.run.manifest["inputs"] if f["role"] == "dem"]
        terrain = None
        if self.tiles is not None:
            try:
                record = json.loads((self.tiles / "tiles.json").read_text(encoding="utf-8"))
                terrain = record["terrain"]
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise RequestError(f"{self.tiles}: tiles.json cannot be read: {exc}") from exc
        same = None if terrain is None or not used else terrain["sha256"] == used[0]
        return {
            "run_id": self.run.run_id,
            "tiles": self.tiles is not None,
            "terrain": terrain is not None,
            "run_has_dem": bool(used),
            "same_dem": same,
        }

    def _measured(self, link_id: str, first: int, last: int) -> object:
        with_measured = [str(k["id"]) for k in self.run.links if k.get("measured") is not None]
        if self.measured is None or link_id not in with_measured:
            return None
        offset = with_measured.index(link_id) * self.steps
        columns = self.measured.read(offset + first, offset + last)
        del columns["link_id"]
        return columns

    def _envelope(
        self, link_id: str, low_s: float, high_s: float, most: int
    ) -> tuple[int, dict[str, list[object]]]:
        """The finest level with at most ``most`` bins that overlap the range."""
        table = self._envelopes
        mine = np.asarray(table.column("link_id").values, dtype=object) == link_id
        level = np.asarray(table.column("level").values, dtype=np.int64)
        start = np.asarray(table.column("time_first_s").values, dtype=np.float64)
        stop = np.asarray(table.column("time_last_s").values, dtype=np.float64)
        overlaps = mine & (stop >= low_s) & (start <= high_s)
        for candidate in sorted(set(level[mine].tolist())):
            rows = np.flatnonzero(overlaps & (level == candidate))
            if rows.size <= most:
                columns: dict[str, list[object]] = {}
                for c in table.columns:
                    if c.name in ("link_id", "level"):
                        continue
                    if isinstance(c.values, tuple):
                        columns[c.name] = [list(c.values[i]) for i in rows.tolist()]
                    else:
                        columns[c.name] = _list(c.values[rows].tolist())
                return int(candidate), columns
        raise RequestError(  # pragma: no cover - the last level is one bin per link
            f"{ENVELOPES_FILE} has no level of at most {most} bins"
        )
