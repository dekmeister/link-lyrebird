"""The local server's limits and the build option (PLAN.md Stage 12; decision 0024)."""

import http.client
import re
import threading
from collections.abc import Iterator
from pathlib import Path

import build_exe
import build_viewer
import pytest

from link_lyrebird.server import LocalServer, Response, ServerError
from link_lyrebird.server.policy import content_security_policy, online_hosts

VIEWER = build_viewer.VIEWER


def api(path: str, query: dict[str, list[str]]) -> Response:
    if path == "fail":
        raise RuntimeError("broken")
    return Response(f"{path} {query}".encode(), "text/plain")


@pytest.fixture
def server(tmp_path: Path) -> Iterator[LocalServer]:
    bundle = tmp_path / "bundle é"
    build_viewer.build(bundle, "default")
    tiles = tmp_path / "tiles"
    (tiles / "terrain").mkdir(parents=True)
    (tiles / "terrain" / "0.terrain").write_bytes(b"zipped")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    with LocalServer(api, bundle, tiles) as running:
        thread = threading.Thread(target=running.serve_forever, daemon=True)
        thread.start()
        yield running
        running.shutdown()
        thread.join()


def ask(
    server: LocalServer, path: str, host: str | None = None, method: str = "GET"
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    connection.putrequest(method, path, skip_host=True)
    connection.putheader("Host", host or f"127.0.0.1:{server.server_port}")
    connection.endheaders()
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response.status, dict(response.getheaders()), body


@pytest.mark.unit
@pytest.mark.parametrize("host", ["0.0.0.0", "", "::", "::1", "192.168.1.10", "localhost"])
@pytest.mark.req("CONV-12.1-01")
def test_refuses_any_address_but_loopback(tmp_path: Path, host: str) -> None:
    with pytest.raises(ServerError, match=r"127\.0\.0\.1 only"):
        LocalServer(api, tmp_path, host=host)


@pytest.mark.unit
@pytest.mark.req("CONV-12.1-01")
def test_binds_to_loopback(server: LocalServer) -> None:
    assert server.socket.getsockname()[0] == "127.0.0.1"


@pytest.mark.unit
@pytest.mark.req("CONV-12.6-02")
def test_default_policy_permits_loopback_only(server: LocalServer) -> None:
    for path in ("/", "/api/x", "/tiles/terrain/0.terrain", "/missing"):
        policy = ask(server, path)[1]["Content-Security-Policy"]
        directives = dict(part.split(" ", 1) for part in policy.split("; "))
        assert directives["default-src"] == "'self'"
        sources = {s for value in directives.values() for s in value.split()}
        assert sources == {"'self'", "'none'"}


@pytest.mark.unit
@pytest.mark.parametrize("host", ["evil.example", "evil.example:80", "127.0.0.1", "127.0.0.1:1"])
@pytest.mark.req("CONV-12.1-04")
def test_refuses_a_request_for_another_host(server: LocalServer, host: str) -> None:
    status, _, body = ask(server, "/", host)
    assert status == 403
    assert b"lyrebird</h1>" not in body


@pytest.mark.unit
@pytest.mark.parametrize(
    "path",
    [
        "/../secret.txt",
        "/%2e%2e/secret.txt",
        "/tiles/../secret.txt",
        "/tiles/..%2fsecret.txt",
        "/tiles/..%5csecret.txt",
        "/tiles//etc/passwd",
        "/tiles/C:%5cWindows%5cwin.ini",
        "/tiles/terrain",
    ],
)
@pytest.mark.req("CONV-12.1-04")
def test_files_outside_the_roots_are_not_served(server: LocalServer, path: str) -> None:
    status, _, body = ask(server, path)
    assert status == 404
    assert b'"secret"' not in body and body != b"secret"


@pytest.mark.unit
def test_serves_files_api_and_errors(server: LocalServer) -> None:
    status, headers, body = ask(server, "/")
    assert (status, headers["Content-Type"]) == (200, "text/html; charset=utf-8")
    assert b"link-lyrebird" in body
    status, headers, body = ask(server, "/tiles/terrain/0.terrain")
    assert (status, headers["Content-Encoding"], body) == (200, "gzip", b"zipped")
    assert ask(server, "/api/a/b?t=1%20s&t=2")[2] == b"a/b {'t': ['1 s', '2']}"
    assert ask(server, "/", method="HEAD")[2] == b""
    assert ask(server, "/", method="POST")[0] == 501
    assert ask(server, "/api/fail")[0] == 500
    assert ask(server, "/")[0] == 200  # still running after the failure


@pytest.mark.unit
def test_port_in_use_is_an_error(server: LocalServer) -> None:
    with pytest.raises(ServerError, match="cannot listen"):
        LocalServer(api, server.bundle, port=server.server_port)


@pytest.mark.unit
@pytest.mark.parametrize("value", [None, "", "1", "true", "ON", "On", " on", "online", "yes"])
@pytest.mark.req("CONV-12.6-07")
@pytest.mark.req("CONV-12.6-02")
def test_only_the_documented_value_selects_online(value: str | None, tmp_path: Path) -> None:
    environ = {} if value is None else {build_viewer.OPTION: value}
    assert build_viewer.variant(environ) == "default"
    build_viewer.build(tmp_path / "b", build_viewer.variant(environ))
    assert online_hosts(tmp_path / "b") == ()
    data = b"".join(p.read_bytes() for p in (tmp_path / "b").rglob("*.*"))
    # The bundle holds CesiumJS itself, so "cesium" is expected; its services are not.
    for word in (b"https://", b"cesium.com", b"virtualearth", b"googleapis", b"arcgis.com"):
        assert word not in data, word


@pytest.mark.unit
@pytest.mark.req("CONV-12.6-02")
@pytest.mark.req("CONV-12.6-03")
def test_neither_bundle_holds_an_access_token(tmp_path: Path) -> None:
    ion = VIEWER / "node_modules" / "@cesium" / "engine" / "Source" / "Core" / "Ion.js"
    token = re.compile(rb"eyJ[A-Za-z0-9_-]{10}")
    assert token.search(ion.read_bytes())  # CesiumJS ships one, so the search can find it
    for chosen in ("default", "online"):
        build_viewer.build(tmp_path / chosen, chosen)
        for path in (p for p in (tmp_path / chosen).rglob("*") if p.is_file()):
            assert not token.search(path.read_bytes()), path


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "default", "online"),
    [
        ("fetch('https://api.example/')", True, False),
        ("fetch('http://api.example/')", True, False),
        ("'eyJhbGciOiJIUzI1NiJ9.e30.x'", True, True),
        ("xmlns='http://www.w3.org/2000/svg'", False, False),
    ],
)
def test_the_scan_finds_addresses_and_tokens(
    tmp_path: Path, text: str, default: bool, online: bool
) -> None:
    (tmp_path / "app.js").write_text(text, encoding="utf-8")
    assert bool(build_viewer.scan(tmp_path, "default")) is default
    assert bool(build_viewer.scan(tmp_path, "online")) is online


@pytest.mark.unit
def test_installing_the_packages_runs_no_scripts() -> None:
    # @ibm/plex-* would send telemetry from its install script (CLAUDE.md rule 9).
    lines = (VIEWER / ".npmrc").read_text(encoding="utf-8").splitlines()
    assert "ignore-scripts=true" in lines


@pytest.mark.unit
def test_online_build_lists_its_hosts_for_data_only(tmp_path: Path) -> None:
    assert build_viewer.variant({build_viewer.OPTION: "on"}) == "online"
    build_viewer.build(tmp_path / "b", "online")
    hosts = online_hosts(tmp_path / "b")
    assert hosts == ("https://api.cesium.com",)
    directives = dict(p.split(" ", 1) for p in content_security_policy(hosts).split("; "))
    assert directives["connect-src"] == "'self' https://api.cesium.com"
    assert directives["default-src"] == "'self'"
    # A rebuild without the option leaves nothing online behind.
    build_viewer.build(tmp_path / "b", "default")
    assert online_hosts(tmp_path / "b") == ()


@pytest.mark.unit
@pytest.mark.parametrize(
    "text",
    ["", "[]", '{"hosts": "https://a.b"}', '{"hosts": ["*"]}', '{"hosts": ["https://a.b; x"]}'],
)
def test_a_malformed_host_list_means_loopback_only(tmp_path: Path, text: str) -> None:
    (tmp_path / "online-hosts.json").write_text(text, encoding="utf-8")
    assert online_hosts(tmp_path) == ()


@pytest.mark.unit
def test_the_two_bundles_have_different_names() -> None:
    names = [build_exe.bundle_name(v) for v in ("default", "online")]
    assert names == ["lyrebird", "lyrebird-online"]
