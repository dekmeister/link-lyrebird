"""Every API response equals the run folder (PLAN.md Stage 12; decision 0024).

The expected values are read from the run folder with pyarrow, not through
link_lyrebird. Comparisons are exact: JSON carries the shortest text that reads
back to the same float64.
"""

from __future__ import annotations

import json
import math
import shutil
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import build_viewer
import numpy as np
import pyarrow.parquet as pq
import pytest
from cli.test_cli_profile import write_terrain_scenario

from link_lyrebird.cli.main import EXIT_INVALID_INPUT, main
from link_lyrebird.results import RunFolderError
from link_lyrebird.results.parquet import write_parquet
from link_lyrebird.results.table import Column, Kind, ResultsTable
from link_lyrebird.server import LocalServer, RunApi
from link_lyrebird.server.api import ParquetRows

ROOT = Path(__file__).resolve().parents[2]


def get(api: RunApi, path: str, **query: object) -> tuple[int, Any]:
    response = api(path, {k: [str(v)] for k, v in query.items()})
    return response.status, json.loads(response.body)


def stored(run: Path, name: str, **where: object) -> dict[str, list[Any]]:
    """The file's rows with the given values."""
    table = pq.read_table(run / name).to_pydict()
    rows = [
        i
        for i in range(len(next(iter(table.values()))))
        if all(table[k][i] == v for k, v in where.items())
    ]
    return {k: [v[i] for i in rows] for k, v in table.items()}


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return measured_run(tmp_path_factory.mktemp("api ünï") / "scenario folder")


def measured_run(folder: Path) -> Path:
    """The free-space example with a dropout (null steps) and measured data on its last link."""
    shutil.copytree(ROOT / "examples" / "free-space", folder)
    log = folder / "logs" / "uav1.csv"
    lines = log.read_text(encoding="utf-8").splitlines(keepends=True)
    log.write_text("".join(lines[:201] + lines[251:]), encoding="utf-8")
    first_s = float(lines[1].split(",")[0])
    (folder / "logs" / "rssi.csv").write_text(
        "t,rssi\n" + "".join(f"{first_s + i!r},{-60 - i % 5}\n" for i in range(5, 50)),
        encoding="utf-8",
    )
    scenario = folder / "scenario.yaml"
    text = scenario.read_text(encoding="utf-8").rstrip() + "\n"
    # A second link on another frequency, so a row taken from the wrong link differs.
    first = text[text.index("  - id: c2_uplink") :]
    second = first.replace("c2_uplink", "second").replace("1.35 GHz", "2.4 GHz")
    assert second.count("2.4 GHz") == 1
    scenario.write_text(
        (text + second).rstrip()
        + "\n    measured:\n      path: logs/rssi.csv\n      time_base: GPS\n"
        "      time: {column: t, format: seconds}\n"
        "      value: {column: rssi, quantity: rx_power, unit: dBm}\n",
        encoding="utf-8",
    )
    assert main(["run", str(scenario), "--out", str(folder / "run")]) == 0
    return folder / "run"


@pytest.fixture(scope="module")
def api(run: Path) -> RunApi:
    return RunApi(run)


@pytest.fixture(scope="module")
def links(run: Path) -> list[str]:
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    return [link["id"] for link in manifest["links"]]


@pytest.mark.e2e
def test_manifest_is_served_byte_for_byte(api: RunApi, run: Path) -> None:
    assert api("run", {}).body == (run / "manifest.json").read_bytes()


@pytest.mark.e2e
@pytest.mark.req("CONV-12.1-05")
def test_budget_is_the_stored_row(api: RunApi, run: Path, links: list[str]) -> None:
    nulls = 0
    for link in links:
        want = stored(run, "results.parquet", link_id=link)
        for i in range(len(want["step"])):
            status, got = get(api, "budget", link=link, time=f"{want['time_s'][i]!r} s")
            assert status == 200
            assert got["columns"] == {k: v[i] for k, v in want.items()}
            assert (got["step"], got["step_time_s"]) == (want["step"][i], want["time_s"][i])
            nulls += got["columns"]["margin_min_db"] is None
    assert nulls  # the dropout was seen


@pytest.mark.unit
@pytest.mark.req("CONV-12.1-05")
def test_time_between_steps_returns_the_nearest_and_says_so(api: RunApi, run: Path) -> None:
    link = stored(run, "results.parquet")["link_id"][0]
    t = stored(run, "results.parquet", link_id=link)["time_s"]
    gap = t[11] - t[10]
    for wanted, want in ((t[10] + 0.4 * gap, 10), (t[10] + 0.6 * gap, 11)):
        _, got = get(api, "budget", link=link, time=f"{wanted!r} s")
        assert got["step_time_s"] == t[want]
        assert got["requested_time_s"] == wanted
        assert got["columns"]["time_s"] == t[want]
    for outside in (t[0] - gap, t[-1] + gap):
        status, got = get(api, "budget", link=link, time=f"{outside!r} s")
        assert status == 400
        assert "outside the run" in got["error"]


@pytest.mark.unit
def test_a_tie_takes_the_earlier_step() -> None:
    from link_lyrebird.results.exports.budget import nearest_step

    # 0.5 is exactly half way between steps at 0 and 1 in binary.
    assert nearest_step(np.array([0.0, 1.0, 2.0]), 1.0, 0.5) == 0
    assert nearest_step(np.array([0.0, 1.0, 2.0]), 1.0, 1.5) == 1


@pytest.mark.e2e
def test_series_of_steps_equals_the_files(api: RunApi, run: Path, links: list[str]) -> None:
    for link in links:
        want = stored(run, "results.parquet", link_id=link)
        n = len(want["step"])
        a, b = n // 4, 3 * n // 4
        low, high = want["time_s"][a], want["time_s"][b - 1]
        status, got = get(api, "series", link=link, from_s=repr(low), to_s=repr(high))
        assert (status, got["level"]) == (200, None)
        assert len(got["columns"]["step"]) == b - a > 10
        for name, values in got["columns"].items():
            assert values == want[name][a:b], name
        measured = stored(run, "measured.parquet", link_id=link)
        if measured["step"]:
            del measured["link_id"]
            assert got["measured"] == {k: v[a:b] for k, v in measured.items()}
        else:
            assert got["measured"] is None
    assert get(api, "series", link=links[-1])[1]["measured"] is not None


@pytest.mark.e2e
def test_long_series_uses_the_finest_envelope_level_that_fits(
    api: RunApi, run: Path, links: list[str]
) -> None:
    n = len(stored(run, "results.parquet", link_id=links[0])["step"])
    for most in (1, 3, math.ceil(n / 16), n - 1):
        _, got = get(api, "series", link=links[0], max_points=most)
        # Levels are bins of 16, 64, 256, ... steps (decision 0022).
        level = next(k for k in range(20) if math.ceil(n / (16 * 4**k)) <= most)
        assert got["level"] == level
        want = stored_envelope(run, links[0], level)
        for name, values in got["columns"].items():
            assert values == want[name], name


def stored_envelope(run: Path, link: str, level: int) -> dict[str, list[Any]]:
    table = pq.read_table(run / "envelopes.parquet").to_pydict()
    rows = [
        i
        for i in range(len(table["level"]))
        if table["link_id"][i] == link and table["level"][i] == level
    ]
    return {k: [v[i] for i in rows] for k, v in table.items()}


@pytest.mark.e2e
def test_czml_equals_the_export(api: RunApi, run: Path, tmp_path: Path) -> None:
    out = tmp_path / "run.czml"
    assert main(["export", "czml", str(run), "--out", str(out)]) == 0
    assert api("czml", {}).body == out.read_bytes()


@pytest.mark.e2e
def test_profile_equals_the_file(tmp_path: Path) -> None:
    folder = tmp_path / "run"
    assert main(["run", str(write_terrain_scenario(tmp_path)), "--out", str(folder)]) == 0
    api = RunApi(folder)
    for step in (0, 3):
        want = stored(folder, "profiles.parquet", link_id="up", step=step)
        status, got = get(api, "profile", time=f"{step} s")
        assert (status, got["step"]) == (200, step)
        assert got["columns"] == {k: v for k, v in want.items() if k not in ("link_id", "step")}
        assert len(got["columns"]["distance_m"]) > 100


@pytest.mark.unit
def test_profile_without_terrain_is_null_with_a_reason(api: RunApi, links: list[str]) -> None:
    status, got = get(api, "profile", link=links[0], time="1 s")
    assert (status, got["columns"]) == (200, None)
    assert "no profile" in got["why_missing"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("path", "query", "status"),
    [
        ("nothing", {}, 404),
        ("budget", {}, 400),
        ("budget", {"time": "12"}, 400),  # no unit
        ("budget", {"time": "1 s", "link": "no-such"}, 400),
        ("series", {"from_s": "x"}, 400),
        ("series", {"max_points": "0"}, 400),
        ("series", {"from_s": "5", "to_s": "1"}, 400),
    ],
)
def test_bad_requests_say_why(
    api: RunApi, links: list[str], path: str, query: dict[str, str], status: int
) -> None:
    got_status, got = get(api, path, **{"link": links[0], **query})
    assert got_status == status
    assert got["error"]


@pytest.mark.unit
@pytest.mark.req("CONV-12.1-05")
def test_infinity_and_missing_values(tmp_path: Path) -> None:
    values = np.array([-np.inf, np.nan, 0.1, np.inf])
    table = ResultsTable((Column("rx_power_min_dbm", Kind.FLOAT64, values),))
    write_parquet(table, tmp_path / "x.parquet", {})
    got = ParquetRows(tmp_path / "x.parquet").read(0, 4)
    assert got == {"rx_power_min_dbm": ["-inf", None, 0.1, "inf"]}


@pytest.mark.unit
def test_a_changed_file_is_refused(run: Path, tmp_path: Path) -> None:
    copy = tmp_path / "run"
    shutil.copytree(run, copy)
    with (copy / "tracks.parquet").open("ab") as handle:
        handle.write(b"x")
    with pytest.raises(RunFolderError, match="does not match the hash"):
        RunApi(copy)
    assert main(["serve", str(copy)]) == EXIT_INVALID_INPUT


@pytest.fixture
def served(api: RunApi, tmp_path: Path) -> Iterator[str]:
    build_viewer.build(tmp_path / "bundle", "default")
    with LocalServer(api, tmp_path / "bundle") as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server.url
        server.shutdown()


@pytest.mark.e2e
def test_over_http(served: str, api: RunApi, links: list[str]) -> None:
    query = urllib.parse.urlencode({"link": links[0], "time": "1.5 s"})
    with urllib.request.urlopen(f"{served}api/budget?{query}", timeout=30) as response:
        assert response.read() == api("budget", {"link": [links[0]], "time": ["1.5 s"]}).body
    with pytest.raises(urllib.error.HTTPError, match="400"):
        urllib.request.urlopen(f"{served}api/budget?link={links[0]}", timeout=30)


# Decision 0025: what the viewer shows.


@pytest.mark.e2e
@pytest.mark.req("CONV-12.4-03")
@pytest.mark.parametrize(("statistic", "end"), [("worst", "min"), ("best", "max")])
def test_display_rows_are_the_stored_row_with_losses_negative(
    api: RunApi, run: Path, links: list[str], statistic: str, end: str
) -> None:
    status, reply = get(api, "display", link=links[1], time="12 s", statistic=statistic)
    assert status == 200
    file = stored(run, "results.parquet", link_id=links[1], step=reply["step"])
    rows = {r["key"]: r for r in reply["rows"]}
    column = {
        "tx_power": ("tx_power_dbm", 1),
        "tx_feeder_loss": ("tx_feeder_loss_db", -1),
        "tx_gain": (f"tx_gain_at_{end}_dbi", 1),
        "basic_loss": (f"basic_loss_at_{end}_db", -1),
        "polarisation_loss": (f"polarisation_loss_at_{end}_db", -1),
        "rx_gain": (f"rx_gain_at_{end}_dbi", 1),
        "rx_feeder_loss": ("rx_feeder_loss_db", -1),
    }
    assert [r["key"] for r in reply["rows"] if r["kind"] == "contribution"] == list(column)
    for key, (name, sign) in column.items():
        assert rows[key]["value"] == sign * file[name][0], key
    assert rows["basic_loss"]["value"] < -80  # a loss, over kilometres at 2.4 GHz
    # Design doc 3: unrounded terms add up; 1e-9 dB is float64 rounding with room.
    total = sum(rows[key]["value"] for key in column)
    assert total == pytest.approx(file[f"rx_power_{end}_dbm"][0], abs=1e-9)
    assert rows["rx_feeder_loss"]["level_dbm"] == pytest.approx(total, abs=1e-9)
    assert reply["sample_time_s"] == file[f"time_at_{end}_s"][0]
    # Directions and gain of each antenna belong to the same sample, and tx is not rx.
    for side in ("tx", "rx"):
        assert reply["directions"][side] == {
            "theta_rad": file[f"{side}_theta_at_{end}_rad"][0],
            "phi_rad": file[f"{side}_phi_at_{end}_rad"][0],
            "gain_dbi": file[f"{side}_gain_at_{end}_dbi"][0],
        }
    assert reply["directions"]["tx"] != reply["directions"]["rx"]


@pytest.mark.e2e
def test_term_series_is_signed_at_steps_and_in_envelopes(
    api: RunApi, run: Path, links: list[str]
) -> None:
    ask = {"link": links[0], "key": "basic_loss"}
    _, steps = get(api, "term", **ask, max_points=20000)
    file = stored(run, "results.parquet", link_id=links[0])["basic_loss_at_min_db"]
    want = [None if v is None else -v for v in file]
    assert steps["level"] is None and steps["columns"]["low"] == steps["columns"]["high"] == want
    _, bins = get(api, "term", **ask, max_points=4)
    assert bins["level"] is not None
    present = [v for v in want if v is not None]
    # The bins cover the whole run, so their extremes are the run's: the dips survive.
    assert min(v for v in bins["columns"]["low"] if v is not None) == min(present)
    assert max(v for v in bins["columns"]["high"] if v is not None) == max(present)
    assert get(api, "term", link=links[0], key="nothing")[0] == 400


@pytest.mark.e2e
def test_measured_values_are_served_at_every_zoom(api: RunApi, run: Path, links: list[str]) -> None:
    """ISSUE-014."""
    _, reply = get(api, "series", link=links[1], max_points=4)
    assert reply["level"] is not None
    file = [
        v for v in stored(run, "measured.parquet")["measured_rx_power_min_dbm"] if v is not None
    ]
    low = [v for v in reply["measured"]["measured_rx_power_min_low_dbm"] if v is not None]
    assert min(low) == min(file)
    assert get(api, "series", link=links[0], max_points=4)[1]["measured"] is None


@pytest.mark.e2e
def test_summary_flags_and_platforms(api: RunApi, run: Path, links: list[str]) -> None:
    _, summary = get(api, "summary", link=links[0])
    file = stored(run, "results.parquet", link_id=links[0])
    missing = sum(v is None for v in file["margin_min_db"])
    step_s = file["time_s"][1] - file["time_s"][0]
    assert missing > 0  # the dropout
    assert summary["no_data_s"] == pytest.approx(missing * step_s, rel=1e-12)
    _, flags = get(api, "flags")
    assert [f["id"] for f in flags["flags"]] == [f"F{i + 1}" for i in range(len(flags["flags"]))]
    gap = next(f for f in flags["flags"] if f["name"] == "missing_rx_position")
    assert gap["end_s"] > gap["start_s"]
    _, at = get(api, "platforms", time="12 s")
    tracks = stored(run, "tracks.parquet", platform_id="uav1", step=at["step"])
    assert at["platforms"]["uav1"]["lat_rad"] == tracks["lat_rad"][0]
    assert at["platforms"]["uav1"]["height_m"] == tracks["height_m"][0]


@pytest.mark.e2e
@pytest.mark.req("CONV-12.4-05")
@pytest.mark.req("CONV-13.1-11")
def test_patterns_are_stored_and_older_runs_say_so(
    api: RunApi, run: Path, tmp_path: Path, links: list[str]
) -> None:
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    antenna = manifest["links"][0]["tx"]
    _, reply = get(api, "patterns", antenna=antenna)
    file = stored(run, "patterns.parquet", antenna=antenna)["gain_dbi"]
    # A null in the pattern is -inf in the file, which JSON carries as text.
    assert reply["columns"]["gain_dbi"] == ["-inf" if v == -math.inf else v for v in file]
    assert len(reply["columns"]["gain_dbi"]) == 91 * 180  # 2 deg in theta and phi
    assert get(api, "patterns", antenna="no/one")[0] == 400
    assert get(api, "buildings")[1]["columns"] is None
    old = tmp_path / "old"
    shutil.copytree(run, old)
    (old / "patterns.parquet").unlink()
    del manifest["patterns"]
    (old / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _, reply = get(RunApi(old), "patterns", antenna=antenna)
    assert (reply["columns"], reply["why_missing"]) == (None, "not stored in this run")


@pytest.mark.construct
@pytest.mark.req("CONV-13.1-11")
@pytest.mark.req("CONV-13.1-12")
def test_buildings_and_bullington_point_of_a_terrain_run(tmp_path: Path) -> None:
    out = tmp_path / "run"
    assert main(["run", str(write_terrain_scenario(tmp_path)), "--out", str(out)]) == 0
    _, reply = get(RunApi(out), "buildings")
    columns = reply["columns"]
    assert columns["ring"] == [0] * 5
    # A 25 m building on a flat 50 m DEM (tests/cli/test_cli_profile.py); float32 DEM.
    assert columns["base_m"] == pytest.approx([50.0] * 5, abs=1e-4)
    assert columns["top_m"] == pytest.approx([75.0] * 5, abs=1e-4)
    rows = stored(out, "results.parquet")
    # The point lies between the antennas, about 3 km apart.
    assert all(0.0 < d < 3010.0 for d in rows["bullington_distance_m"])
    # Line of sight over flat ground well below the ray: nu_max is negative (P.526-16 eq. 51).
    assert all(v < 0.0 for v in rows["bullington_nu"])
