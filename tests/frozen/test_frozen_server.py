"""Stage 12 frozen checks: the server and the tile builder from the executable.

PLAN.md, Windows executable track: "The server starts from the executable,
binds to loopback and serves a run". The tile command proves that GDAL's PNG
driver is bundled. The folder has spaces and non-ASCII characters.
"""

import http.client
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from tiles.test_build_tiles import build_inputs

from link_lyrebird.cli.main import EXIT_OK, main

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "free-space"


def _env(folder: Path) -> dict[str, str]:
    env = {"PATH": str(folder)}
    if sys.platform == "win32":
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    return env


def _listening(port: int) -> set[str]:
    """Local addresses with a TCP socket listening on ``port``, from the system's own table."""
    if sys.platform == "win32":
        table = subprocess.run(
            ["netstat", "-an", "-p", "tcp"], capture_output=True, text=True, check=True
        ).stdout
        rows = [line.split() for line in table.splitlines()]
        # Columns: protocol, local address, foreign address, state. A listening socket has
        # foreign port 0, whatever the display language calls its state.
        return {
            r[1].rsplit(":", 1)[0]
            for r in rows
            if len(r) >= 4 and r[1].endswith(f":{port}") and r[2].endswith(":0")
        }
    found = set()
    for name in ("tcp", "tcp6"):
        for line in Path(f"/proc/net/{name}").read_text(encoding="ascii").splitlines()[1:]:
            address, state = line.split()[1], line.split()[3]
            host, hex_port = address.split(":")
            if int(hex_port, 16) == port and state == "0A":  # 0A is LISTEN
                found.add(host)
    # /proc/net/tcp writes IPv4 addresses as little-endian hexadecimal.
    return {"127.0.0.1" if host == "0100007F" else host for host in found}


@pytest.mark.frozen
@pytest.mark.req("CONV-12.1-01")
@pytest.mark.req("CONV-12.7-06")
def test_server_runs_from_the_executable(frozen_exe: Path, tmp_path: Path) -> None:
    folder = tmp_path / "frozen server ünï"
    folder.mkdir()
    run = folder / "run"
    assert main(["run", str(EXAMPLE / "scenario.yaml"), "--out", str(run)]) == EXIT_OK
    process = subprocess.Popen(
        [str(frozen_exe), "serve", str(run)],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=_env(folder),
        cwd=folder,
    )
    try:
        assert process.stdout is not None
        line = process.stdout.readline()
        match = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
        assert match, line
        port = int(match[1])
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        connection.request("GET", "/api/run")
        response = connection.getresponse()
        assert response.read() == (run / "manifest.json").read_bytes()
        assert "default-src 'self'" in str(response.getheader("Content-Security-Policy"))
        connection.request("GET", "/")
        page = connection.getresponse()
        assert (page.status, b"link-lyrebird" in page.read()) == (200, True)
        connection.close()
        assert _listening(port) == {"127.0.0.1"}
    finally:
        process.terminate()
        process.wait(timeout=60)


@pytest.mark.frozen
@pytest.mark.req("CONV-12.2-01")
def test_tiles_from_the_executable_match_the_library(frozen_exe: Path, tmp_path: Path) -> None:
    folder = tmp_path / "frozen tiles ünï"
    scenario = build_inputs(folder)
    frozen, plain = folder / "frozen", folder / "plain"
    result = subprocess.run(
        [str(frozen_exe), "tiles", str(scenario), "--out", str(frozen), "--max-zoom", "7"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_env(folder),
        cwd=folder,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert main(["tiles", str(scenario), "--out", str(plain), "--max-zoom", "7"]) == EXIT_OK
    files = {p.relative_to(plain) for p in plain.rglob("*.*")}
    assert files == {p.relative_to(frozen) for p in frozen.rglob("*.*")}
    assert {p.suffix for p in files} == {".json", ".terrain", ".png"}
    for name in sorted(files):
        assert (frozen / name).read_bytes() == (plain / name).read_bytes(), name


@pytest.mark.frozen
@pytest.mark.req("CONV-12.6-02")
def test_default_bundle_holds_no_online_address(frozen_exe: Path) -> None:
    viewer = frozen_exe.parent / "_internal" / "link_lyrebird" / "server" / "_viewer"
    files = [p for p in viewer.rglob("*") if p.is_file()]
    assert (viewer / "index.html") in files
    for path in files:
        assert b"https://" not in path.read_bytes(), path
