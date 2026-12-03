"""CZML for 3D replay (design doc 12.3, 13.2; decision 0023).

- A moving platform has sampled positions and orientations at the step
  centres, in one interval per unbroken stretch, so a client does not
  interpolate across a gap. A fixed platform has constant ones.
- Orientation rotates Cesium's model axes (x forward, y left, z up) to
  Earth-fixed axes: our body axes (x forward, y right, z down) turned 180
  degrees about x. Component order is x, y, z, w.
- Each antenna on a link is an entity at its phase centre (lever arm applied),
  and each link is a straight line between its two antennas.
- A link line is coloured by the band of its worst margin in the step, dashed
  where the step is flagged and hidden where it has no result.

It holds no margin numbers: CZML clients interpolate sampled numbers, and JSON
has no infinity. Numbers come from the results file.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import numpy as np

from link_lyrebird.geometry.antenna_frame import antenna_position_ecef
from link_lyrebird.geometry.attitude import Attitude
from link_lyrebird.geometry.frames import ecef_to_ned_matrix, geodetic_to_ecef
from link_lyrebird.results.exports.data import (
    ExportError,
    FloatArray,
    RunData,
    flag_rows,
    floats,
    runs_of,
)

BANDS: tuple[tuple[str, float, tuple[int, int, int, int]], ...] = (
    # (name, upper margin bound in dB, RGBA). Provisional until Stage 13's visual direction.
    # The colours are distinct under colour-vision deficiency, whichever two are adjacent.
    ("below 0 dB", 0.0, (244, 114, 48, 255)),
    ("0 to 10 dB", 10.0, (0, 184, 148, 255)),
    ("10 dB or more", np.inf, (37, 125, 224, 255)),
)


def band_index(margin_db: float) -> int:
    """Index into BANDS; a margin equal to a bound is in the band above it."""
    return next((i for i, (_, upper, _) in enumerate(BANDS) if margin_db < upper), len(BANDS) - 1)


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
    bands = "; ".join(f"{name}: rgba {rgba}" for name, _, rgba in BANDS)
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
                "margin_bands": {"string": bands},
                "dashed": {"string": "the step is flagged (see the manifest)"},
            },
        },
    ]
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
            packets.append(
                {
                    "id": f"antenna/{pid}/{antenna['id']}",
                    "name": f"{pid}/{antenna['id']}",
                    "parent": f"platform/{pid}",
                    "position": place(ecef, "cartesian"),
                }
            )
    for link in run.links:
        rows = run.rows(run.table, "link_id", str(link["id"]))
        margin = floats(run.table, "margin_min_db", rows).tolist()
        flagged = [bool(f) for f in flag_rows(run.table, rows)]
        states = [
            None if np.isnan(m) else (band_index(m), f)
            for m, f in zip(margin, flagged, strict=True)
        ]
        # The boundary between steps i - 1 and i; the last one ends the run.
        times = t.tolist()

        def edge(i: int, times: list[float] = times) -> str:
            return run.utc(times[i] - half if i < len(times) else times[-1] + half)

        def material(state: Any) -> dict[str, Any]:
            if state is None:
                return {"solidColor": {"color": {"rgba": [0, 0, 0, 0]}}}
            color = {"color": {"rgba": list(BANDS[state[0]][2])}}
            return {"polylineDash": color} if state[1] else {"solidColor": color}

        packets.append(
            {
                "id": f"link/{link['id']}",
                "name": str(link["id"]),
                "polyline": {
                    "positions": {
                        "references": [
                            f"antenna/{link['tx']}#position",
                            f"antenna/{link['rx']}#position",
                        ]
                    },
                    "arcType": "NONE",
                    "width": 2,
                    "show": _intervals(
                        run, [s is not None for s in states], edge, lambda s: {"boolean": s}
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
