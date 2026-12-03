"""lyrebird view and the start page (PLAN.md Stage 13; decision 0025)."""

from __future__ import annotations

import json
import shutil
import urllib.request
from pathlib import Path

import pytest

from link_lyrebird.cli import view
from link_lyrebird.cli.main import main

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A working folder with one run in ./runs and the settings file kept out of the home."""
    folder = tmp_path / "wörk ing"
    shutil.copytree(ROOT / "examples" / "free-space", folder / "in")
    out = folder / "runs" / "first"
    assert main(["run", str(folder / "in" / "scenario.yaml"), "--out", str(out)]) == 0
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "index.html").write_text("page", encoding="utf-8")
    monkeypatch.setattr(view, "viewer_bundle", lambda: bundle)
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.chdir(folder)
    return folder


@pytest.mark.e2e
@pytest.mark.req("CONV-12.7-04")
def test_browser_option_opens_the_served_page(
    here: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, object] = {}

    def browse(url: str) -> bool:
        with urllib.request.urlopen(url, timeout=10) as page:
            seen["page"] = page.read()
        with urllib.request.urlopen(url + "api/runs", timeout=10) as reply:
            seen["runs"] = json.load(reply)["runs"]
        raise KeyboardInterrupt

    monkeypatch.setattr("webbrowser.open", browse)
    assert main(["view", "--browser"]) == 0
    assert seen["page"] == b"page"
    (run,) = seen["runs"]  # type: ignore[misc]
    assert (run["name"], run["links"]) == ("first", ["c2_uplink"])
    assert main(["view", "runs/nothing", "--browser"]) == 1
    assert "cannot open the viewer" in capsys.readouterr().err


@pytest.mark.e2e
@pytest.mark.req("CONV-12.7-04")
def test_without_a_window_the_message_names_the_browser_option(
    here: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_runtime(url: str) -> None:
        raise view.NoWindowError("no WebView2")

    monkeypatch.setattr(view, "WINDOWS", True)
    monkeypatch.setattr(view, "open_window", no_runtime)
    assert main(["view", "runs/first"]) == 1
    assert "--browser" in capsys.readouterr().err
