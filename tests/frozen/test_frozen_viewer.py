"""Stage 13 frozen checks: the viewer from the executable (PLAN.md, Windows executable track)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from frozen.test_frozen_server import _env
from pipeline.test_pipeline_terrain import _ridge_flight
from viewer.browser import chromium, session
from viewer.test_viewer import budget, go, text_of

from link_lyrebird.cli.main import EXIT_OK, main

pytestmark = pytest.mark.frozen
WEBVIEW2 = Path(os.environ.get("PROGRAMFILES(X86)", "/")) / "Microsoft/EdgeWebView/Application"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("frozen viewer ünï")
    scenario = _ridge_flight(folder, "  gap_limit: 0.5 s\n")
    assert main(["run", str(scenario), "--out", str(folder / "run")]) == EXIT_OK
    return folder / "run"


@contextmanager
def started(
    exe: Path, folder: Path, *arguments: str, **extra: str
) -> Iterator[tuple[subprocess.Popen[str], str]]:
    """The executable, and the address it prints. Settings go to ``folder``."""
    settings = "APPDATA" if sys.platform == "win32" else "XDG_CONFIG_HOME"
    process = subprocess.Popen(
        [str(exe), *arguments],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env={**_env(folder), settings: str(folder / "settings"), **extra},
        cwd=folder,
    )
    try:
        assert process.stdout is not None
        line = process.stdout.readline()
        match = re.search(r"http://127\.0\.0\.1:\d+/", line)
        assert match, line
        yield process, match[0]
    finally:
        process.terminate()
        process.wait(timeout=60)


@pytest.mark.req("CONV-12.7-04")
@pytest.mark.req("CONV-12.7-06")
def test_the_executable_opens_the_viewer_in_a_browser(
    frozen_exe: Path, run: Path, tmp_path: Path
) -> None:
    # Python's webbrowser module starts the program named in BROWSER with the address.
    if sys.platform == "win32":
        program = tmp_path / "browser.cmd"
        program.write_text("@echo %~1>opened.txt\n", encoding="ascii")
    else:
        program = tmp_path / "browser"
        program.write_text('#!/bin/sh\necho "$1" > opened.txt\n', encoding="ascii")
        program.chmod(0o755)
    opened = tmp_path / "opened.txt"
    with started(frozen_exe, tmp_path, "view", str(run), "--browser", BROWSER=str(program)) as (
        _,
        url,
    ):
        end = time.monotonic() + 60
        while not (opened.is_file() and opened.read_text("ascii").strip()):
            assert time.monotonic() < end, "no browser was started"
            time.sleep(0.2)
        assert opened.read_text("ascii").strip() == url
        with chromium() as browser, session(browser) as shown:
            shown.url = url
            shown.page.goto(url)
            shown.wait("document.documentElement.dataset.globe === 'ready'")
            for time_s in (3.0, 10.0, 40.0):
                go(shown, time_s)
                at = shown.page.evaluate("lyrebird.store.state.time_s")
                query = f"api/display?link=up&time={at}%20s&statistic=worst"
                with urllib.request.urlopen(url + query, timeout=30) as reply:
                    rows = json.load(reply)["rows"]
                page = budget(shown)
                assert {r["key"]: text_of(r["value"]) for r in rows} == {
                    key: value for key, (value, _, _) in page.items()
                }
            assert shown.outside(url) == []
            assert shown.problems == []


@pytest.mark.skipif(sys.platform != "win32", reason="the embedded window is for Windows")
@pytest.mark.skipif(not WEBVIEW2.is_dir(), reason="the WebView2 runtime is not installed")
def test_the_embedded_window_opens(frozen_exe: Path, run: Path, tmp_path: Path) -> None:
    with started(frozen_exe, tmp_path, "view", str(run)) as (process, _):
        show = f"(Get-Process -Id {process.pid}).MainWindowTitle"
        end = time.monotonic() + 90
        while True:
            assert process.poll() is None, "the window did not open"
            title = subprocess.run(
                ["powershell", "-NoProfile", "-Command", show],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip()
            if title == "link-lyrebird":
                break
            assert time.monotonic() < end, f"no window; the title is {title!r}"
            time.sleep(1)
        # pywebview reports a missing runtime soon after it makes the window.
        time.sleep(10)
        assert process.poll() is None
