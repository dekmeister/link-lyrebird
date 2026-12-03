"""CZML for 3D replay (design doc 12.3, 13.2; decision 0023).

- A moving platform has sampled positions and orientations at the step
  centres, in one interval per unbroken stretch, so a client does not
  interpolate across a gap. A fixed platform has constant ones.
- Orientation rotates Cesium's model axes (x forward, y left, z up) to
  Earth-fixed axes: our body axes (x forward, y right, z down) turned 180
  degrees about x. Component order is x, y, z, w.
- Each antenna on a link is an entity at its phase centre (lever arm applied),
  and each link is a straight line between its two antennas.
- A link line has the colour and pattern of its worst margin's state in the step
  (``results.display``; decision 0025) and is hidden where it has no result. A
  second, wider line under it marks the flagged steps.
- Each antenna's boresight (its +x axis; design doc 5.1) is a line of fixed
  length. The length means nothing.

It holds no margin numbers: CZML clients interpolate sampled numbers, and JSON
has no infinity. Numbers come from the results file.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import numpy as np

from link_lyrebird.geometry.antenna_frame import antenna_position_ecef, antenna_vector_to_ecef
from link_lyrebird.geometry.attitude import Attitude, Mounting
from link_lyrebird.geometry.frames import ecef_to_ned_matrix, geodetic_to_ecef
from link_lyrebird.results.display import margin_state, marginal_limit_db
from link_lyrebird.results.exports.data import (
    ExportError,
    FloatArray,
    RunData,
    flag_rows,
    floats,
    runs_of,
)

RGBA = tuple[int, int, int, int]
STATES: dict[str, tuple[RGBA, int | None, int]] = {
    # state: (RGBA, dash length in pixels or None for solid, 16-bit dash pattern). The colours
    # are the owner's on-globe palette (docs/ui/tokens); the patterns are its dashes 8 4 and 2 3,
    # to the nearest sixteenth, so a state never depends on colour alone.
    "good": ((90, 166, 245, 255), None, 0),
    "marginal": ((242, 193, 78, 255), 12, 0b1111111111100000),
    "failed": ((226, 80, 138, 255), 5, 0b1111110000000000),
}
CASING_RGBA: RGBA = (11, 14, 17, 255)
"""Dark edge, or gap between dashes, so that a line is seen over any imagery."""
FLAG_RGBA: RGBA = (194, 179, 247, 110)
BORESIGHT_RGBA: RGBA = (233, 237, 241, 255)
BORESIGHT_M = 200.0
"""Length of a boresight line, for display only."""


def model_to_ecef_xyzw(lat_rad: FloatArray, lon_rad: FloatArray, body_to_ned: FloatArray) -> Any:
    """Cesium model axes to Earth-fixed axes, quaternions (N, 4)."""
    from scipy.spatial.transform import Rotation

    ned_to_ecef = Rotation.from_matrix(np.swapaxes(ecef_to_ned_matrix(lat_rad, lon_rad), -1, -2))
    flip = Rotation.from_euler("x", np.pi)
    body = Attitude.from_quaternion_xyzw(body_to_ned).rotation
    return (ned_to_ecef * body * flip).as_quat(canonical=True)


def _sampled(
    run: RunData, time_s: FloatArray, values: FloatArray, key: str, epoch: str
) -> list[dict[str, Any]]:
    """One CZML interval per unbroken stretch of rows with every value present."""
    out = []
    present = (~np.isnan(values).any(axis=1)).tolist()
    for first, last, ok in runs_of(present):
        if not ok:
            continue
        samples = np.column_stack([time_s[first:last], values[first:last]])
        start, stop = run.utc(float(time_s[first])), run.utc(float(time_s[last - 1]))
        out.append(
            {
                "interval": f"{start}/{stop}",
                "epoch": epoch,
                "interpolationAlgorithm": "LINEAR",
                "interpolationDegree": 1,
                key: samples.ravel().tolist(),
            }
        )
    return out


def _intervals(
    run: RunData, states: list[Any], edge: Callable[[int], str], render: Callable[[Any], Any]
) -> list[dict[str, Any]]:
    return [
        {"interval": f"{edge(first)}/{edge(last)}", **render(state)}
        for first, last, state in runs_of(states)
    ]


def czml_document(run: RunData) -> list[dict[str, Any]]:
    """The packets of the run."""
    epoch = run.utc(0.0)
    t = floats(run.table, "time_s", run.rows(run.table, "link_id", str(run.links[0]["id"])))
    half = run.analysis_step_s / 2
    start, stop = run.utc(float(t[0]) - half), run.utc(float(t[-1]) + half)
    on_links = list(dict.fromkeys(str(link[end]) for link in run.links for end in ("tx", "rx")))
    packets: list[dict[str, Any]] = [
        {
            "id": "document",
            "name": f"{run.manifest['scenario']['name']} (run {run.run_id})",
            "version": "1.0",
            "clock": {
                "interval": f"{start}/{stop}",
                "currentTime": start,
                "range": "CLAMPED",
                "step": "SYSTEM_CLOCK_MULTIPLIER",
            },
        },
        {
            "id": "lyrebird-run",
            "properties": {
                "run_id": {"string": run.run_id},
                "margin_states": {
                    "string": "failed: below 0 dB; marginal: from 0 dB to the link's limit; "
                    "good: at or above it"
                },
                "marginal_limits_db": {
                    "string": "; ".join(f"{k['id']}: {marginal_limit_db(k)!r}" for k in run.links)
                },
                "flagged": {"string": "flag/<link> is shown where the step is flagged"},
            },
        },
    ]
    boresights: list[dict[str, Any]] = []
    for pid, record in run.platforms.items():
        fixed = record["kind"] == "fixed"
        if fixed:
            p = record["position"]
            geodetic = np.array([[p["lat_rad"], p["lon_rad"], p["height_m"]]])
            quats = np.array([p["body_to_ned_xyzw"]])
        else:
            rows = run.rows(run.tracks, "platform_id", pid)
            geodetic = np.column_stack(
                [floats(run.tracks, c, rows) for c in ("lat_rad", "lon_rad", "height_m")]
            )
            quats = np.column_stack([floats(run.tracks, f"body_to_ned_q{c}", rows) for c in "xyzw"])
        degrees = np.column_stack(
            [np.degrees(geodetic[:, 1]), np.degrees(geodetic[:, 0]), geodetic[:, 2]]
        )
        ok = ~(np.isnan(geodetic).any(axis=1) | np.isnan(quats).any(axis=1))
        oriented = np.full((len(ok), 4), np.nan)
        if ok.any():
            oriented[ok] = model_to_ecef_xyzw(geodetic[ok, 0], geodetic[ok, 1], quats[ok])

        def place(values: FloatArray, key: str, fixed: bool = fixed) -> Any:
            if fixed:
                return {key: values[0].tolist()}
            return _sampled(run, t, values, key, epoch)

        packets.append(
            {
                "id": f"platform/{pid}",
                "name": pid,
                "position": place(degrees, "cartographicDegrees"),
                "orientation": place(oriented, "unitQuaternion"),
                "point": {"pixelSize": 8, "color": {"rgba": [25, 25, 25, 255]}},
            }
        )
        for antenna in record["antennas"]:
            if f"{pid}/{antenna['id']}" not in on_links:
                continue
            ecef = np.full((len(ok), 3), np.nan)
            if ok.any():
                reference = geodetic_to_ecef(geodetic[ok, 0], geodetic[ok, 1], geodetic[ok, 2])
                ecef[ok] = antenna_position_ecef(
                    reference,
                    Attitude.from_quaternion_xyzw(quats[ok]),
                    np.asarray(antenna["lever_arm_body_m"], dtype=np.float64),
                )
            tip = np.full((len(ok), 3), np.nan)
            if ok.any():
                axis = antenna_vector_to_ecef(
                    np.array([1.0, 0.0, 0.0]),  # the boresight: antenna +x (design doc 5.1)
                    reference,
                    Attitude.from_quaternion_xyzw(quats[ok]),
                    Mounting.from_ypr(*antenna["mounting_ypr_rad"]),
                )
                tip[ok] = ecef[ok] + BORESIGHT_M * axis
            name = f"{pid}/{antenna['id']}"
            packets.append({"id": f"boresight-tip/{name}", "position": place(tip, "cartesian")})
            boresights.append(
                {
                    "id": f"boresight/{name}",
                    "name": f"{name} boresight",
                    "polyline": {
                        "positions": {
                            "references": [
                                f"antenna/{name}#position",
                                f"boresight-tip/{name}#position",
                            ]
                        },
                        "arcType": "NONE",
                        "width": 1.5,
                        "material": {"solidColor": {"color": {"rgba": list(BORESIGHT_RGBA)}}},
                    },
                }
            )
            packets.append(
                {
                    "id": f"antenna/{pid}/{antenna['id']}",
                    "name": f"{pid}/{antenna['id']}",
                    "parent": f"platform/{pid}",
                    "position": place(ecef, "cartesian"),
                }
            )
    packets += boresights
    for link in run.links:
        rows = run.rows(run.table, "link_id", str(link["id"]))
        margin = floats(run.table, "margin_min_db", rows).tolist()
        flagged = [bool(f) for f in flag_rows(run.table, rows)]
        limit = marginal_limit_db(link)
        states = [margin_state(m, limit) for m in margin]
        # The boundary between steps i - 1 and i; the last one ends the run.
        times = t.tolist()

        def edge(i: int, times: list[float] = times) -> str:
            return run.utc(times[i] - half if i < len(times) else times[-1] + half)

        def material(state: Any) -> dict[str, Any]:
            if state == "no_data":
                return {"solidColor": {"color": {"rgba": [0, 0, 0, 0]}}}
            rgba, length, pattern = STATES[state]
            color = {"color": {"rgba": list(rgba)}}
            if length is None:
                outline = {"outlineColor": {"rgba": list(CASING_RGBA)}, "outlineWidth": 1.5}
                return {"polylineOutline": {**color, **outline}}
            dash = {"gapColor": {"rgba": list(CASING_RGBA)}, "dashLength": length}
            return {"polylineDash": {**color, **dash, "dashPattern": pattern}}

        positions = {
            "references": [f"antenna/{link['tx']}#position", f"antenna/{link['rx']}#position"]
        }
        packets.append(
            {
                "id": f"flag/{link['id']}",
                "name": f"{link['id']}: flagged",
                "polyline": {
                    "positions": positions,
                    "arcType": "NONE",
                    "width": 11,
                    "show": _intervals(
                        run,
                        [f and s != "no_data" for f, s in zip(flagged, states, strict=True)],
                        edge,
                        lambda s: {"boolean": s},
                    ),
                    "material": {"solidColor": {"color": {"rgba": list(FLAG_RGBA)}}},
                },
            }
        )
        packets.append(
            {
                "id": f"link/{link['id']}",
                "name": str(link["id"]),
                "polyline": {
                    "positions": positions,
                    "arcType": "NONE",
                    "width": 6,
                    "show": _intervals(
                        run, [s != "no_data" for s in states], edge, lambda s: {"boolean": s}
                    ),
                    "material": _intervals(run, states, edge, material),
                },
            }
        )
    return packets


def czml_text(run: RunData) -> str:
    try:
        return json.dumps(czml_document(run), allow_nan=False, separators=(",", ":")) + "\n"
    except ValueError as exc:  # pragma: no cover - every value is checked finite above
        if isinstance(exc, ExportError):
            raise
        raise ExportError(f"cannot write CZML: {exc}") from exc
