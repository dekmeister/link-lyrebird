"""GeoPackage track with link attributes (design doc 13.2; decision 0023).

Layer ``link_track``: one point per link per step per moving platform of the
link, at the platform's reference point at T_k, with every results column as
an attribute. Coordinates are WGS 84 with ellipsoidal heights (EPSG:4979). A
missing position is a null geometry and a missing value is NULL; a -inf stays
a value.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

import numpy as np

from link_lyrebird.ingest.gis import require_local_path
from link_lyrebird.results.exports.data import ExportError, RunData, floats
from link_lyrebird.results.table import Kind

LAYER = "link_track"


def _point_z(lon_deg: float, lat_deg: float, height_m: float) -> bytes | None:
    """ISO WKB Point Z (type 1001), little-endian; None where the position is missing."""
    if np.isnan(lon_deg):
        return None
    return struct.pack("<BIddd", 1, 1001, lon_deg, lat_deg, height_m)


def export_gpkg(run: RunData, out: Path) -> None:
    import pyogrio
    from pyogrio import raw

    require_local_path(out)
    if out.exists():
        raise ExportError(f"{out}: already exists; an export never overwrites a file")
    blocks: list[tuple[str, slice, slice]] = []
    for link in run.links:
        link_id = str(link["id"])
        ends = dict.fromkeys(str(link[end]).split("/")[0] for end in ("tx", "rx"))
        for pid in ends:
            if run.platforms[pid]["kind"] == "log":
                blocks.append(
                    (
                        pid,
                        run.rows(run.table, "link_id", link_id),
                        run.rows(run.tracks, "platform_id", pid),
                    )
                )
    geometry: list[bytes | None] = []
    for _, _, track in blocks:
        geometry += [
            _point_z(*p)
            for p in zip(
                np.degrees(floats(run.tracks, "lon_rad", track)).tolist(),
                np.degrees(floats(run.tracks, "lat_rad", track)).tolist(),
                floats(run.tracks, "height_m", track).tolist(),
                strict=True,
            )
        ]
    names = ["run_id", "platform_id", "time_utc"]
    data: list[Any] = [
        np.full(len(geometry), run.run_id, dtype=object),
        np.concatenate([np.full(r.stop - r.start, p, dtype=object) for p, r, _ in blocks]),
        np.array(
            [
                run.utc_or_blank(t) or None
                for _, r, _ in blocks
                for t in floats(run.table, "time_s", r).tolist()
            ],
            dtype=object,
        ),
    ]
    for column in run.table.columns:
        names.append(column.name)
        if column.kind is Kind.FLAGS:
            values: Any = np.array(
                [";".join(row) for _, r, _ in blocks for row in column.values[r]],
                dtype=object,
            )
        else:
            values = np.concatenate([np.asarray(column.values[r]) for _, r, _ in blocks])
        data.append(values)
    # GDAL stamps a GeoPackage with the time of writing; the run's own time keeps it repeatable.
    pyogrio.set_gdal_config_options({"OGR_CURRENT_DATE": run.manifest["run_time_utc"]})
    try:
        raw.write(
            str(out),
            np.array(geometry, dtype=object),
            data,
            names,
            layer=LAYER,
            driver="GPKG",
            geometry_type="Point Z",
            crs="EPSG:4979",
            nan_as_null=True,
            dataset_metadata={"lyrebird_run_id": run.run_id},
        )
    except pyogrio.errors.DataSourceError as exc:
        raise ExportError(f"{out}: {exc}") from exc
    finally:
        pyogrio.set_gdal_config_options({"OGR_CURRENT_DATE": None})
