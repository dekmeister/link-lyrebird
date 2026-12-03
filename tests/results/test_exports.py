"""Stage 11 exports, re-read with other libraries (design doc 13.2; decision 0023).

The run is examples/free-space with three changes that make the awkward values
appear: the log has a dropout longer than the gap limit (null steps), the
aircraft's antenna is off its reference point, and a second link is measured.
Expected values are the run folder's own, as design doc 13 requires ("exports
and the viewer always agree"); tolerances are zero unless stated.
"""

import io
import json
import math
import shutil
import sqlite3
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from synthetic.geoid import australia_linear_grid

from link_lyrebird.cli.main import EXIT_INVALID_INPUT, EXIT_OK, main
from link_lyrebird.geometry.attitude import Attitude
from link_lyrebird.geometry.frames import geodetic_to_ecef, ned_vector_to_ecef
from link_lyrebird.results import read_tracks
from link_lyrebird.results.exports.czml import BORESIGHT_M, STATES, czml_document
from link_lyrebird.results.exports.data import RunData, floats, load_run_data

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "tests" / "data" / "czml" / "Schema"
KML = "{http://www.opengis.net/kml/2.2}"
GX = "{http://www.google.com/kml/ext/2.2}"


@pytest.fixture(scope="module")
def run_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("exports ünï") / "scenario folder"
    shutil.copytree(ROOT / "examples" / "free-space", folder)
    log = folder / "logs" / "uav1.csv"
    lines = log.read_text(encoding="utf-8").splitlines(keepends=True)
    # 10 Hz log: drop 20.0 s to 24.9 s, far longer than the 0.5 s gap limit.
    log.write_text("".join(lines[:201] + lines[251:]), encoding="utf-8")
    first_s = float(lines[1].split(",")[0])
    (folder / "logs" / "rssi.csv").write_text(
        "t,rssi\n" + "".join(f"{first_s + i!r},{-60 - i % 5}\n" for i in range(5, 50)),
        encoding="utf-8",
    )
    scenario = folder / "scenario.yaml"
    text = scenario.read_text(encoding="utf-8").rstrip() + (
        "\n    measured:\n      path: logs/rssi.csv\n      time_base: GPS\n"
        "      time: {column: t, format: seconds}\n"
        "      value: {column: rssi, quantity: rx_power, unit: dBm}\n"
    )
    scenario.write_text(text, encoding="utf-8")
    assert main(["run", str(scenario), "--out", str(folder / "run")]) == EXIT_OK
    return folder / "run"


@pytest.fixture(scope="module")
def run(run_folder: Path) -> RunData:
    return load_run_data(run_folder)


def export(run_folder: Path, out: Path, *args: str) -> Path:
    assert main(["export", args[0], str(run_folder), "--out", str(out), *args[1:]]) == EXIT_OK
    return out


def same(a: Any, b: Any) -> bool:
    """Exactly equal, with NaN equal to NaN."""
    return bool(np.array_equal(np.asarray(a, float), np.asarray(b, float), equal_nan=True))


@pytest.mark.e2e
@pytest.mark.req("CONV-13.2-01")
@pytest.mark.req("CONV-13.2-02")
def test_csv_and_parquet_read_back_with_pandas(
    run_folder: Path, run: RunData, tmp_path: Path
) -> None:
    pd = pytest.importorskip("pandas")
    a = pd.read_csv(export(run_folder, tmp_path / "r.csv", "csv"))
    b = pd.read_parquet(export(run_folder, tmp_path / "r.parquet", "parquet"))
    for frame in (a, b):
        assert list(frame.columns) == ["run_id", *run.table.names()]
        assert set(frame["run_id"].astype(str)) == {run.run_id}
        for name in run.table.names():
            if name.endswith(("_dbm", "_db", "_m", "_s", "_dbi", "_rad", "_k")):
                assert same(frame[name], run.table.column(name).values), name
    assert a["margin_min_db"].isna().sum() >= 6  # the dropout and the run's two edge steps


@pytest.mark.e2e
@pytest.mark.req("CONV-13.2-03")
def test_geopackage_reads_back_with_gdal_and_sqlite(
    run_folder: Path, run: RunData, tmp_path: Path
) -> None:
    from pyogrio import raw

    out = export(run_folder, tmp_path / "träck.gpkg", "gpkg")
    meta, _, geometry, fields = raw.read(str(out))
    assert meta["crs"] == "EPSG:4979"
    values = dict(zip(meta["fields"].tolist(), fields, strict=True))
    assert set(values["run_id"]) == {run.run_id}
    for name in ("margin_min_db", "range_at_max_m", "time_s", "rx_theta_at_min_rad"):
        assert same(values[name], run.table.column(name).values), name
    tracks = run.tracks
    for i, wkb in enumerate(geometry):
        lat = float(floats(tracks, "lat_rad")[i])
        if math.isnan(lat):
            assert wkb is None
            continue
        lon, la, h = struct.unpack("<ddd", wkb[-24:])
        assert (lon, la, h) == (
            math.degrees(floats(tracks, "lon_rad")[i]),
            math.degrees(lat),
            floats(tracks, "height_m")[i],
        )
    assert any(g is None for g in geometry)
    # Without GDAL: missing is SQL NULL, not zero or NaN text.
    with sqlite3.connect(out) as db:
        rows = db.execute("SELECT margin_min_db, typeof(margin_min_db) FROM link_track").fetchall()
    db.close()
    for (value, kind), stored in zip(rows, floats(run.table, "margin_min_db"), strict=True):
        assert kind == "null" if math.isnan(stored) else value == stored


def _czml_validator() -> Any:
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    registry = referencing.Registry()
    documents = {}
    for path in sorted(SCHEMA.rglob("*.json")):
        schema = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(schema, dict) and "$id" in schema:
            documents[path.relative_to(SCHEMA).as_posix()] = schema
            registry = registry.with_resource(
                schema["$id"], referencing.Resource.from_contents(schema)
            )
    return jsonschema.Draft7Validator(documents["Document.json"], registry=registry)


@pytest.mark.e2e
@pytest.mark.req("CONV-12.3-01")
@pytest.mark.req("CONV-13.2-04")
def test_czml_follows_the_published_schema_and_the_run(
    run_folder: Path, run: RunData, tmp_path: Path
) -> None:
    """The schema is czml-writer's own (tests/data/czml)."""
    text = export(run_folder, tmp_path / "r.czml", "czml").read_text(encoding="utf-8")
    document = json.loads(text)
    validator = _czml_validator()
    assert [e.message for e in validator.iter_errors(document)] == []
    broken = json.loads(text)
    broken[2]["point"]["pixelSize"] = {"number": "eight"}
    assert list(validator.iter_errors(broken))  # the validator can fail
    packets = {p["id"]: p for p in document}
    assert packets["lyrebird-run"]["properties"]["run_id"] == {"string": run.run_id}
    position = packets["platform/uav1"]["position"]
    assert len(position) == 2  # one stretch each side of the dropout
    got = np.concatenate([np.reshape(p["cartographicDegrees"], (-1, 4)) for p in position])
    t = run.tracks
    ok = ~np.isnan(floats(t, "lat_rad"))
    want = [np.degrees(floats(t, "lon_rad")), np.degrees(floats(t, "lat_rad"))]
    assert same(got, np.column_stack([floats(t, "time_s"), *want, floats(t, "height_m")])[ok])
    # Each step's colour is the band of its stored worst margin, and it is hidden if null.
    line = packets["link/c2_uplink"]["polyline"]
    assert line["arcType"] == "NONE"
    for margin, time_s in zip(
        floats(run.table, "margin_min_db"), floats(run.table, "time_s"), strict=True
    ):
        at = run.utc(float(time_s))

        def current(items: list[dict[str, Any]], at: str = at) -> dict[str, Any]:
            return next(i for i in items if i["interval"].split("/")[1] > at)

        assert current(line["show"])["boolean"] == (not math.isnan(margin))
        if not math.isnan(margin):
            state = "failed" if margin < 0 else "marginal" if margin < 3 else "good"
            material = current(line["material"])
            shown = material.get("polylineOutline") or material["polylineDash"]
            assert tuple(shown["color"]["rgba"]) == STATES[state][0]
            assert ("polylineDash" in material) == (state != "good")  # never colour alone


@pytest.mark.construct
@pytest.mark.req("CONV-12.4-01")
def test_czml_boresight_is_the_antenna_x_axis(run: RunData) -> None:
    """A belly mounting (roll 180) leaves antenna +x along the nose; +z would point down.

    The nose in ECEF comes from ned_vector_to_ecef, which the CZML boresight does not use.
    1e-5 m: differences of ECEF coordinates of 6e6 m, resolved to about 1e-9 m, with room.
    """
    (antenna,) = run.platforms["uav1"]["antennas"]
    assert antenna["mounting_ypr_rad"] == pytest.approx([0.0, 0.0, math.pi], abs=1e-12)
    packets = {p["id"]: p for p in czml_document(run)}
    row = 7

    def at(entity: str) -> Any:
        return np.reshape(packets[entity]["position"][0]["cartesian"], (-1, 4))[row]

    start, tip = at("antenna/uav1/c2_belly"), at("boresight-tip/uav1/c2_belly")
    assert start[0] == tip[0]
    t = run.tracks
    i = int(np.flatnonzero(floats(t, "time_s") == start[0])[0])
    body = Attitude.from_quaternion_xyzw([floats(t, f"body_to_ned_q{c}")[i] for c in "xyzw"])
    nose = ned_vector_to_ecef(
        body.body_to_ned(np.array([1.0, 0.0, 0.0])),
        float(floats(t, "lat_rad")[i]),
        float(floats(t, "lon_rad")[i]),
    )
    assert np.allclose(tip[1:] - start[1:], BORESIGHT_M * nose, atol=1e-5)


@pytest.mark.construct
@pytest.mark.req("CONV-13.2-04")
def test_czml_axes_and_antenna_ends(run: RunData) -> None:
    """Model x is the nose, model z is up and y is left of the nose (Cesium: x forward, z up).

    The stored quaternion turns body axes to NED, so the body axes in ECEF come from
    ned_vector_to_ecef, which the CZML quaternion does not use. 1e-9 is float rounding.
    """
    from scipy.spatial.transform import Rotation

    packets = {p["id"]: p for p in czml_document(run)}
    sample = np.reshape(packets["platform/uav1"]["orientation"][0]["unitQuaternion"], (-1, 5))[7]
    t = run.tracks
    i = int(np.flatnonzero(floats(t, "time_s") == sample[0])[0])
    lat, lon, h = (float(floats(t, c)[i]) for c in ("lat_rad", "lon_rad", "height_m"))
    body = Attitude.from_quaternion_xyzw([floats(t, f"body_to_ned_q{c}")[i] for c in "xyzw"])
    forward, right, down = (ned_vector_to_ecef(body.body_to_ned(v), lat, lon) for v in np.eye(3))
    model = Rotation.from_quat(sample[1:]).as_matrix()
    assert np.allclose(model[:, 0], forward, atol=1e-9)
    assert np.allclose(model[:, 1], -right, atol=1e-9)
    assert np.allclose(model[:, 2], -down, atol=1e-9)
    # A nearly level aircraft's model z points away from the Earth's centre.
    assert model[:, 2] @ geodetic_to_ecef(lat, lon, h) > 0
    # The line ends at the antenna: the lever arm is (0.42, 0, 0.18) m, 0.457 m long. 1e-6 m
    # is the resolution of ECEF coordinates of 6e6 m after a few operations, with room.
    ant = np.reshape(packets["antenna/uav1/c2_belly"]["position"][0]["cartesian"], (-1, 4))[7]
    offset = ant[1:] - geodetic_to_ecef(lat, lon, h)
    assert np.allclose(offset, 0.42 * forward + 0.18 * down, atol=1e-6)
    # The fixed mast is 12 m up (lever arm z = -12 m, level site): same latitude, +12 m.
    mast = packets["antenna/gcs/mast"]["position"]["cartesian"]
    want = geodetic_to_ecef(math.radians(-30), math.radians(140), 227.0)
    assert np.allclose(mast, want, atol=1e-6)


def _kml(path: Path) -> tuple[ET.Element, list[tuple[float, float, float]], list[str]]:
    root = ET.parse(path).getroot()
    coords = [tuple(map(float, (c.text or "").split())) for c in root.iter(f"{GX}coord")]
    return root, coords, [w.text or "" for w in root.iter(f"{KML}when")]  # type: ignore[return-value]


@pytest.mark.e2e
@pytest.mark.req("CONV-13.2-05")
def test_kml_heights_are_above_the_geoid(run_folder: Path, run: RunData, tmp_path: Path) -> None:
    """H = h - N with a synthetic grid whose N is a closed form (tests/synthetic/geoid.py).

    Bilinear interpolation of that grid is exact up to float32 storage: 1e-3 m.
    """
    import pyogrio
    from synthetic.geoid import linear_undulation

    grid = australia_linear_grid(tmp_path / "grid.gtx")
    out = export(run_folder, tmp_path / "r.kml", "kml", "--geoid-grid", str(grid))
    root, coords, when = _kml(out)
    t = run.tracks
    ok = ~np.isnan(floats(t, "lat_rad"))
    lat, lon = np.degrees(floats(t, "lat_rad")[ok]), np.degrees(floats(t, "lon_rad")[ok])
    got = np.array(coords)
    assert same(got[:, 0], lon) and same(got[:, 1], lat)
    undulation = linear_undulation(lat, lon)
    assert np.abs(undulation).min() > 0.01  # a missed conversion would show
    assert np.allclose(got[:, 2], floats(t, "height_m")[ok] - undulation, rtol=0, atol=1e-3)
    assert when == [run.utc(float(x)) for x in floats(t, "time_s")[ok]]
    assert len(list(root.iter(f"{GX}Track"))) == 2
    data = next(
        a for a in root.iter(f"{GX}SimpleArrayData") if a.get("name") == "margin_min_db c2_uplink"
    )
    stored = floats(run.table, "margin_min_db")[ok][: len(data)]
    cells = [float(v.text) if v.text else math.nan for v in data]
    assert same(cells, stored)
    assert run.run_id in (root.findtext(f"{KML}Document/{KML}name") or "")
    assert {str(p) for p in pyogrio.list_layers(str(out))[:, 0]}  # GDAL reads it
    # No grid, or a grid that does not cover the track, is refused and writes nothing.
    with pytest.raises(SystemExit):
        main(["export", "kml", str(run_folder), "--out", str(tmp_path / "n.kml")])
    missing = ["--out", str(tmp_path / "n.kml"), "--geoid-grid", str(tmp_path / "absent.gtx")]
    assert main(["export", "kml", str(run_folder), *missing]) == EXIT_INVALID_INPUT
    assert not (tmp_path / "n.kml").exists()


@pytest.mark.reference
@pytest.mark.req("CONV-13.2-05")
def test_kml_heights_with_the_real_egm96_grid(
    run_folder: Path, run: RunData, tmp_path: Path, reference_data: Any
) -> None:
    """us_nga_egm96_15.tif (docs/reference-data.md), read here with rasterio, not PROJ.

    The grid steps 0.25 deg; the four nodes round the track bound N there.
    """
    import rasterio

    grid = reference_data.path("geoid/us_nga_egm96_15.tif", "EGM96 geoid grid")
    out = export(run_folder, tmp_path / "e.kml", "kml", "--geoid-grid", str(grid))
    _, coords, _ = _kml(out)
    t = run.tracks
    ok = ~np.isnan(floats(t, "lat_rad"))
    got = floats(t, "height_m")[ok] - np.array(coords)[:, 2]
    with rasterio.open(grid) as data:
        near = [
            float(v[0])
            for v in data.sample(
                [(x, y) for x in (139.75, 140, 140.25) for y in (-30.25, -30, -29.75)]
            )
        ]
    assert min(near) - 1e-3 <= got.min() and got.max() <= max(near) + 1e-3
    assert abs(got).min() > 1.0  # N is several metres here, so h was not copied


@pytest.mark.e2e
@pytest.mark.req("CONV-13.2-06")
def test_budget_at_a_time_states_the_step(
    run_folder: Path, run: RunData, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pd = pytest.importorskip("pandas")
    # 30.4 s and the same instant in UTC are nearest to step 30 (1 s steps from the epoch).
    capsys.readouterr()
    texts = []
    for at in ("30.4 s", "2026-01-01T00:00:30.4Z"):
        assert main(["export", "budget", str(run_folder), "--at", at]) == EXIT_OK
        texts.append(capsys.readouterr().out)
    for text in texts:
        frame = pd.read_csv(io.StringIO(text))
        assert set(frame["step"]) == {30} and set(frame["run_id"]) == {run.run_id}
        assert set(frame["step_time_s"]) == {30.0}
        by_term = frame.set_index("term")
        row = int(np.flatnonzero(floats(run.table, "time_s") == 30.0)[0])

        def stored(name: str, row: int = row) -> float:
            return float(floats(run.table, name)[row])

        assert float(by_term.loc["margin", "worst"]) == stored("margin_min_db")
        assert float(by_term.loc["margin", "mean"]) == stored("margin_mean_db")
        assert float(by_term.loc["tx_gain", "best"]) == stored("tx_gain_at_max_dbi")
        assert float(by_term.loc["tx_power", "step_value"]) == stored("tx_power_dbm")
        assert float(by_term.loc["rx_theta", "worst"]) == math.degrees(
            stored("rx_theta_at_min_rad")
        )
        assert pd.isna(by_term.loc["model_loss", "step_value"])
    for bad in ("61 s", "-1 s", "30", "2026-13-01T00:00:00Z"):
        assert main(["export", "budget", str(run_folder), f"--at={bad}"]) == EXIT_INVALID_INPUT
    pdf = export(run_folder, tmp_path / "b.pdf", "budget", "--at", "30 s").read_bytes()
    assert pdf.startswith(b"%PDF") and run.run_id.encode() in pdf


@pytest.mark.e2e
@pytest.mark.req("CONV-13.2-07")
@pytest.mark.req("CONV-13.2-01")
def test_plots_carry_the_run_id(run_folder: Path, run: RunData, tmp_path: Path) -> None:
    for series in ("margin", "rx_power", "snr"):
        png = export(run_folder, tmp_path / f"{series}.png", "plot", "--series", series)
        data = png.read_bytes()
        assert data.startswith(b"\x89PNG") and run.run_id.encode() in data
    svg = export(run_folder, tmp_path / "p.svg", "plot").read_text(encoding="utf-8")
    assert run.run_id in svg and ET.fromstring(svg).tag.endswith("svg")
    bad = ["export", "plot", str(run_folder), "--out", str(tmp_path / "p.gif")]
    assert main(bad) == EXIT_INVALID_INPUT


@pytest.mark.unit
@pytest.mark.req("CONV-13.2-01")
@pytest.mark.req("CONV-13.2-08")
def test_exports_repeat_byte_for_byte_and_never_overwrite(
    run_folder: Path, run: RunData, tmp_path: Path
) -> None:
    grid = australia_linear_grid(tmp_path / "grid.gtx")
    cases: list[tuple[str, list[str]]] = [
        ("a.csv", ["csv"]),
        ("a.parquet", ["parquet"]),
        ("a.gpkg", ["gpkg"]),
        ("a.czml", ["czml"]),
        ("a.kml", ["kml", "--geoid-grid", str(grid)]),
        ("o.csv", ["outages"]),
        ("b.csv", ["budget", "--at", "30 s"]),
        ("b.pdf", ["budget", "--at", "30 s"]),
        ("p.png", ["plot"]),
        ("p.svg", ["plot"]),
        ("c.csv", ["comparison"]),
    ]
    for name, args in cases:
        first = export(run_folder, tmp_path / name, *args)
        second = export(run_folder, tmp_path / f"again-{name}", *args)
        data = first.read_bytes()
        assert data == second.read_bytes(), name
        if not name.endswith(".parquet"):  # checked with pandas: compressed here
            assert run.run_id.encode() in data, name
        command = ["export", args[0], str(run_folder), "--out", str(first), *args[1:]]
        assert main(command) == EXIT_INVALID_INPUT, name
        assert first.read_bytes() == data


@pytest.mark.construct
@pytest.mark.req("CONV-13.1-08")
def test_tracks_hold_the_log_positions_and_gaps(run_folder: Path) -> None:
    """The synthetic log's rows at whole seconds are its samples, so the stored track is the
    log (10 Hz, steps of 1 s). 1e-12 rad is 6 um; 1e-6 m is ECEF rounding and back."""
    lines = (run_folder.parent / "logs" / "uav1.csv").read_text(encoding="utf-8").splitlines()
    header = lines[0].split(",")
    body = [dict(zip(header, map(float, line.split(",")), strict=True)) for line in lines[1:]]
    first = body[0]["gps_time_s"]
    log = {round(r["gps_time_s"] - first, 3): r for r in body}
    t = read_tracks(run_folder)
    checked = 0
    for i, time_s in enumerate(floats(t, "time_s").tolist()):
        row = log.get(round(time_s, 3))
        lat = floats(t, "lat_rad")[i]
        if row is None:
            assert math.isnan(lat)
            continue
        assert abs(lat - math.radians(row["lat_deg"])) < 1e-12
        assert abs(floats(t, "height_m")[i] - row["height_m"]) < 1e-6
        want = Attitude.from_euler_ypr(
            *(math.radians(row[k]) for k in ("yaw_deg", "pitch_deg", "roll_deg"))
        ).quaternion_xyzw()
        got = [floats(t, f"body_to_ned_q{c}")[i] for c in "xyzw"]
        assert np.allclose(got, want, atol=1e-12)
        checked += 1
    assert checked > 50 and np.isnan(floats(t, "lat_rad")).sum() >= 5


@pytest.mark.unit
@pytest.mark.req("CONV-13.1-08")
def test_runs_without_tracks_are_refused_clearly(
    run_folder: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = tmp_path / "old"
    shutil.copytree(run_folder, old)
    manifest = json.loads((old / "manifest.json").read_text(encoding="utf-8"))
    del manifest["tracks"]
    (old / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert main(["export", "gpkg", str(old), "--out", str(tmp_path / "x.gpkg")]) == 1
    assert "run it again" in capsys.readouterr().err
    assert main(["export", "csv", str(old), "--out", str(tmp_path / "x.csv")]) == EXIT_OK
