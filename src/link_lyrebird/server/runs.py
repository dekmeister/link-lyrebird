"""The start page's list of runs, and the API of the one chosen (decision 0025).

``runs`` lists the run folders directly inside one folder. Every other path takes
``run=<name>`` and is answered by that run's API. A name is used only if it is in
the list, so a request cannot open a folder elsewhere.
"""

from __future__ import annotations

import json
import threading
from http import HTTPStatus
from pathlib import Path

from link_lyrebird.results.run_folder import MANIFEST_FILE, RunFolderError
from link_lyrebird.server.api import Query, RunApi
from link_lyrebird.server.http import Response, error


def list_runs(folder: Path) -> list[dict[str, object]]:
    """Complete run folders in ``folder``, newest run time first, then by name."""
    found: list[dict[str, object]] = []
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        try:
            manifest = json.loads((path / MANIFEST_FILE).read_text(encoding="utf-8"))
            found.append(
                {
                    "name": path.name,
                    "run_id": str(manifest["run_id"]),
                    "scenario": str(manifest["scenario"]["name"]),
                    "run_time_utc": str(manifest["run_time_utc"]),
                    "links": [str(link["id"]) for link in manifest["links"]],
                }
            )
        except (OSError, ValueError, KeyError, TypeError):
            continue  # not a run folder, or one still being written
    found.sort(key=lambda run: str(run["run_time_utc"]), reverse=True)
    return found


class RunsApi:
    def __init__(self, folder: Path, tiles: Path | None = None) -> None:
        self.folder = folder
        self.tiles = tiles
        self._lock = threading.Lock()
        self._open: tuple[str, RunApi] | None = None

    def _api(self, name: str) -> RunApi:
        with self._lock:  # opening a run checks every file's hash, so keep the last one
            if self._open is None or self._open[0] != name:
                self._open = (name, RunApi(self.folder / name, self.tiles))
            return self._open[1]

    def __call__(self, path: str, query: Query) -> Response:
        if path == "runs":
            runs = {"folder": str(self.folder.resolve()), "runs": list_runs(self.folder)}
            return Response((json.dumps(runs, ensure_ascii=False) + "\n").encode())
        name = query.get("run", [""])[-1]
        if name not in [run["name"] for run in list_runs(self.folder)]:
            return error(HTTPStatus.NOT_FOUND, f"no run {name!r} in {self.folder}")
        try:
            api = self._api(name)
        except RunFolderError as exc:
            return error(HTTPStatus.CONFLICT, str(exc))
        return api(path, {k: v for k, v in query.items() if k != "run"})
