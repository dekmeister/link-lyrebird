"""The settings file, its one write route, and the list of runs (decision 0025)."""

from __future__ import annotations

import http.client
import json
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from link_lyrebird.cli.main import main
from link_lyrebird.server import LocalServer, Response, RunApi, RunsApi, Settings, settings_path

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def server(tmp_path: Path) -> Iterator[LocalServer]:
    settings = Settings(tmp_path / "cönfig" / "viewer.json")
    with LocalServer(lambda p, q: Response(b"{}"), tmp_path, settings=settings) as running:
        thread = threading.Thread(target=running.serve_forever, daemon=True)
        thread.start()
        yield running
        running.shutdown()
        thread.join()


def put(
    server: LocalServer, body: bytes = b'{"theme": "light"}', path: str = "/api/settings",
    **changed: str | None,
) -> int:  # fmt: skip
    own = f"127.0.0.1:{server.server_port}"
    headers = {"Host": own, "Origin": f"http://{own}", "Content-Type": "application/json"}
    for name, value in changed.items():
        headers[name.replace("_", "-")] = value  # type: ignore[assignment]
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    connection.putrequest("PUT", path, skip_host=True)
    for name, value in {"Content-Length": str(len(body)), **headers}.items():
        if value is not None:
            connection.putheader(name, value)
    connection.endheaders(body)
    status = connection.getresponse().status
    connection.close()
    return status


@pytest.mark.unit
@pytest.mark.req("CONV-12.1-06")
def test_only_this_servers_page_can_write_and_only_settings(server: LocalServer) -> None:
    assert server.settings is not None
    path = server.settings.path
    other = "http://example.test"
    assert put(server, Origin=other) == 403
    assert put(server, Origin=None) == 403
    assert put(server, Host="example.test", Origin=other) == 403
    assert put(server, Content_Type="text/plain") == 415
    assert put(server, path="/api/run") == 405
    assert put(server, b'{"path": "x"}') == 400  # not a setting
    assert put(server, b'{"theme": "pink"}') == 400
    assert put(server, b"[1]") == put(server, b"{") == 400
    assert put(server, b" " * 20_000) == 413
    assert not path.exists()  # none of these wrote anything
    assert put(server) == 200
    assert json.loads(path.read_text(encoding="utf-8")) == {"theme": "light"}
    assert put(server, b'{"inspector_width_px": 700, "theme": null}') == 200
    assert server.settings.read() == {"inspector_width_px": 700}


@pytest.mark.unit
@pytest.mark.req("CONV-12.6-02")
def test_the_default_build_has_no_token_setting(tmp_path: Path) -> None:
    path = tmp_path / "viewer.json"
    path.write_text('{"ion_token": "abc", "theme": "dusk", "x": 1}', encoding="utf-8")
    assert Settings(path).read() == {"theme": "dusk"}
    with pytest.raises(ValueError, match="ion_token"):
        Settings(path).write(b'{"ion_token": "abc"}')
    assert Settings(path, online=True).read() == {"theme": "dusk", "ion_token": "abc"}
    path.write_text("broken", encoding="utf-8")
    assert Settings(path).read() == {}


@pytest.mark.e2e
def test_only_listed_runs_open_and_tiles_are_compared(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "examples" / "free-space", tmp_path / "in")
    scenario = str(tmp_path / "in" / "scenario.yaml")
    runs = tmp_path / "runs"
    assert main(["run", scenario, "--out", str(runs / "a b")]) == 0
    assert main(["run", scenario, "--out", str(tmp_path / "elsewhere")]) == 0
    (runs / "unfinished").mkdir()
    api = RunsApi(runs)
    listed = json.loads(api("runs", {}).body)["runs"]
    assert [run["name"] for run in listed] == ["a b"]
    assert api("summary", {"run": ["a b"]}).status == 200
    for name in ("../elsewhere", "..", "", "unfinished", str(tmp_path / "elsewhere")):
        assert api("summary", {"run": [name]}).status == 404
    # The run's manifest is given a DEM by hand: only its hash is compared.
    manifest_path = runs / "a b" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["inputs"].append({"role": "dem", "path": "x", "sha256": "11", "size_bytes": 1})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    tiles = tmp_path / "tiles"
    tiles.mkdir()
    for sha, same in (("11", True), ("22", False)):
        (tiles / "tiles.json").write_text(json.dumps({"terrain": {"sha256": sha}}), "utf-8")
        reply = json.loads(RunApi(runs / "a b", tiles)("tiles", {}).body)
        assert reply["same_dem"] is same
    assert json.loads(RunApi(runs / "a b")("tiles", {}).body)["same_dem"] is None


@pytest.mark.unit
def test_without_a_home_folder_settings_last_for_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A Windows service account can have neither APPDATA nor a profile; serve must still run."""

    def no_home() -> Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", no_home)
    assert settings_path({}) is None
    settings = Settings(None)
    assert settings.read() == {}
    assert settings.write(b'{"theme": "light"}') == {"theme": "light"}
    assert settings.read() == {"theme": "light"}
    assert settings.write(b'{"theme": null}') == {}
