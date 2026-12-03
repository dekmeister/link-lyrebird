"""``lyrebird tiles`` and ``lyrebird serve`` (PLAN.md Stage 12; decision 0024)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import build_viewer
import pytest
from tiles.test_build_tiles import build_inputs, write_scenario

from link_lyrebird import resources
from link_lyrebird.cli.main import EXIT_INVALID_INPUT, EXIT_OK, main
from link_lyrebird.server import LocalServer

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("serve") / "example"
    shutil.copytree(ROOT / "examples" / "free-space", folder)
    assert main(["run", str(folder / "scenario.yaml"), "--out", str(folder / "run")]) == EXIT_OK
    return folder / "run"


@pytest.mark.e2e
def test_tiles_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    scenario = build_inputs(tmp_path / "in")
    args = ["tiles", str(scenario), "--out", str(tmp_path / "out"), "--max-zoom", "2"]
    assert main(args) == EXIT_OK
    printed = json.loads(capsys.readouterr().out)
    stored = json.loads((tmp_path / "out" / "tiles.json").read_text(encoding="utf-8"))
    assert printed == {"folder": str(tmp_path / "out"), **stored}
    assert stored["terrain"]["max_zoom"] == stored["imagery"]["max_zoom"] == 2
    assert main(args) == EXIT_INVALID_INPUT
    assert "already exists" in capsys.readouterr().err
    broken = tmp_path / "broken.yaml"
    broken.write_text("schema_version: 1\n", encoding="utf-8")
    assert main(["tiles", str(broken), "--out", str(tmp_path / "x")]) == EXIT_INVALID_INPUT


@pytest.mark.unit
@pytest.mark.parametrize(
    ("environment", "message"),
    [
        ("  dem: {path: none.tif, vertical_datum: WGS84_ellipsoid, kind: DTM}", "none.tif"),
        ("  imagery: {path: none.tif}", "no such file"),
        ("  imagery: {path: dem.tif}", "8-bit"),  # the float32 DEM is not an image
    ],
)
def test_tiles_command_refuses_bad_inputs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], environment: str, message: str
) -> None:
    build_inputs(tmp_path)
    scenario = write_scenario(tmp_path, environment)
    assert main(["tiles", str(scenario), "--out", str(tmp_path / "out")]) == EXIT_INVALID_INPUT
    assert message in capsys.readouterr().err
    assert not (tmp_path / "out" / "tiles.json").exists()  # never looks complete


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in install folder, so the test does not depend on a built bundle."""
    monkeypatch.setattr(resources, "_PACKAGE", tmp_path / "package")
    return tmp_path / "package"


@pytest.mark.e2e
def test_serve_command_prints_its_address_and_stops(
    run: Path, package: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    build_viewer.build(package / "server" / "_viewer", "default")

    def interrupted(self: LocalServer) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(LocalServer, "serve_forever", interrupted)
    assert main(["serve", str(run)]) == EXIT_OK
    out = capsys.readouterr().out
    assert "at http://127.0.0.1:" in out
    assert out.endswith("stopped\n")


@pytest.mark.unit
def test_serve_command_refusals(
    run: Path, package: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["serve", str(run)]) == EXIT_INVALID_INPUT
    assert "tools/build_viewer.py" in capsys.readouterr().err
    assert main(["serve", str(run), "--tiles", str(tmp_path)]) == EXIT_INVALID_INPUT
    assert "no tiles.json" in capsys.readouterr().err
    assert main(["serve", str(tmp_path / "no-run")]) == EXIT_INVALID_INPUT
    assert "not a complete run folder" in capsys.readouterr().err
