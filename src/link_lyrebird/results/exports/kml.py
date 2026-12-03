"""KML tracks (design doc 13.2; decision 0023).

KML altitudes are heights above the EGM96 geoid (OGC KML 2.3, 12-007r2,
section 6.2), not above the ellipsoid, so the export needs a geoid grid and
refuses to run without one: H = h - N (design doc 4.3).

A moving platform is a ``gx:MultiTrack`` with one ``gx:Track`` per unbroken
stretch, so no line is drawn across a gap, and its margin columns are per-point
arrays. A fixed platform is a point. A missing margin is an empty value and
-inf is ``-INF`` (the XML Schema spelling of a double).
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from link_lyrebird.geometry.datum import DatumError, GeoidGrid
from link_lyrebird.results.exports.data import ExportError, RunData, floats, runs_of

KML = "http://www.opengis.net/kml/2.2"
GX = "http://www.google.com/kml/ext/2.2"


def _k(tag: str) -> str:
    return f"{{{KML}}}{tag}"


def _g(tag: str) -> str:
    return f"{{{GX}}}{tag}"


def _add(parent: ET.Element, tag: str, text: str | None = None, **attributes: str) -> ET.Element:
    element = ET.SubElement(parent, tag, attributes)
    element.text = text
    return element


def _double(value: float) -> str:
    """XML Schema double; a missing value is empty."""
    if np.isnan(value):
        return ""
    return {np.inf: "INF", -np.inf: "-INF"}.get(value, repr(value))


def kml_bytes(run: RunData, geoid_grid: Path) -> bytes:
    """The KML document; ``geoid_grid`` must be an EGM96 grid (PROJ GTX or GeoTIFF)."""
    ET.register_namespace("", KML)
    ET.register_namespace("gx", GX)
    grid = GeoidGrid(geoid_grid.resolve(), "EGM96")
    root = ET.Element(_k("kml"))
    document = _add(root, _k("Document"))
    _add(document, _k("name"), f"{run.manifest['scenario']['name']} (run {run.run_id})")
    try:
        grid_sha = hashlib.sha256(geoid_grid.read_bytes()).hexdigest()
    except OSError as exc:
        raise ExportError(f"{geoid_grid}: {exc.strerror or exc}") from exc
    _add(
        document,
        _k("description"),
        f"run_id {run.run_id}. Altitudes are above the EGM96 geoid, from the ellipsoidal heights "
        f"of the run and the grid {geoid_grid.name} (sha256 {grid_sha}).",
    )
    links = {
        pid: [
            str(link["id"])
            for link in run.links
            if pid in (str(link["tx"]).split("/")[0], str(link["rx"]).split("/")[0])
        ]
        for pid in run.platforms
    }
    schema = _add(document, _k("Schema"), id="steps", name="steps")
    _add(schema, _g("SimpleArrayField"), name="step", type="int")
    for link in run.links:
        _add(schema, _g("SimpleArrayField"), name=f"margin_min_db {link['id']}", type="double")
    for pid, record in run.platforms.items():
        place = _add(document, _k("Placemark"), id=f"platform-{pid}")
        _add(place, _k("name"), pid)
        try:
            if record["kind"] == "fixed":
                p = record["position"]
                h = float(
                    grid.ellipsoidal_to_orthometric(p["lat_rad"], p["lon_rad"], p["height_m"])
                )
                point = _add(place, _k("Point"))
                _add(point, _k("altitudeMode"), "absolute")
                lon, lat = np.degrees(p["lon_rad"]), np.degrees(p["lat_rad"])
                _add(point, _k("coordinates"), f"{float(lon)!r},{float(lat)!r},{h!r}")
                continue
            rows = run.rows(run.tracks, "platform_id", pid)
            lat_rad, lon_rad, height_m, time_s = (
                floats(run.tracks, c, rows) for c in ("lat_rad", "lon_rad", "height_m", "time_s")
            )
            ok = ~np.isnan(lat_rad)
            msl = np.full(lat_rad.size, np.nan)
            if ok.any():
                msl[ok] = grid.ellipsoidal_to_orthometric(lat_rad[ok], lon_rad[ok], height_m[ok])
        except DatumError as exc:
            raise ExportError(str(exc)) from exc
        steps = np.asarray(run.tracks.column("step").values[rows], dtype=np.int64)
        margins = {
            lid: floats(run.table, "margin_min_db", run.rows(run.table, "link_id", lid))
            for lid in links[pid]
        }
        multi = _add(place, _g("MultiTrack"))
        _add(multi, _k("altitudeMode"), "absolute")
        _add(multi, _g("interpolate"), "0")
        for first, last, present in runs_of(ok.tolist()):
            if not present:
                continue
            track = _add(multi, _g("Track"))
            _add(track, _k("altitudeMode"), "absolute")
            for i in range(first, last):
                _add(track, _k("when"), run.utc(float(time_s[i])))
            lon_deg, lat_deg = np.degrees(lon_rad).tolist(), np.degrees(lat_rad).tolist()
            for i in range(first, last):
                _add(track, _g("coord"), f"{lon_deg[i]!r} {lat_deg[i]!r} {float(msl[i])!r}")
            extended = _add(track, _k("ExtendedData"))
            values = _add(extended, _k("SchemaData"), schemaUrl="#steps")
            array = _add(values, _g("SimpleArrayData"), name="step")
            for i in range(first, last):
                _add(array, _g("value"), str(int(steps[i])))
            for lid, margin in margins.items():
                array = _add(values, _g("SimpleArrayData"), name=f"margin_min_db {lid}")
                for i in range(first, last):
                    _add(array, _g("value"), _double(float(margin[i])))
    body: bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return body + b"\n"
