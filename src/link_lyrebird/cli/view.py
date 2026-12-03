"""``lyrebird view`` and ``lyrebird`` with no arguments (design doc 12.7; decision 0025)."""

from __future__ import annotations

import importlib
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any

from link_lyrebird.resources import ResourceError, viewer_bundle
from link_lyrebird.results import RunFolderError
from link_lyrebird.server import (
    LocalServer,
    RunApi,
    RunsApi,
    ServerError,
    Settings,
    settings_path,
)
from link_lyrebird.server.policy import online_hosts

WINDOWS = sys.platform == "win32"
RUNS = Path("runs")
TILES = Path("tiles")
WEBVIEW2_ARGUMENTS = (
    # Chromium switches that stop the runtime's own background requests. What they cannot
    # stop (its updater, for example) is listed in decision 0025.
    "--disable-background-networking --disable-component-update --disable-domain-reliability "
    "--disable-sync --no-pings --disable-features=msSmartScreenProtection"
)


class NoWindowError(RuntimeError):
    """No embedded window can be opened on this machine."""


def make_server(run: Path | None, tiles: Path | None, port: int) -> LocalServer:
    """The server of one run, or of the start page if ``run`` is None.

    The start page uses the tiles in ./tiles, if there are any, unless ``tiles`` is given.
    Raises ServerError, RunFolderError or ResourceError.
    """
    if run is None and tiles is None and (TILES / "tiles.json").is_file():
        tiles = TILES
    if tiles is not None and not (tiles / "tiles.json").is_file():
        raise ServerError(f"{tiles}: not a complete tile folder (no tiles.json)")
    api = RunsApi(RUNS, tiles) if run is None else RunApi(run, tiles)
    bundle = viewer_bundle()
    settings = Settings(settings_path(), online=bool(online_hosts(bundle)))
    return LocalServer(api, bundle, tiles, port=port, settings=settings)


def open_window(url: str) -> None:
    """Show ``url`` in an embedded window until it is closed. Windows with WebView2 only."""
    if not WINDOWS:
        raise NoWindowError("the embedded window is for Windows only")
    import os

    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = WEBVIEW2_ARGUMENTS
    try:
        webview: Any = importlib.import_module("webview")
        # Without this, pywebview can fall back to the MSHTML control, which has no WebGL.
        webview.create_window("link-lyrebird", url, width=1600, height=900)
        webview.start(gui="edgechromium", private_mode=True)
    except Exception as exc:  # pywebview and .NET raise many types for a missing runtime
        raise NoWindowError(f"{type(exc).__name__}: {exc}") from exc


def run_view(run: Path | None, tiles: Path | None, *, browser: bool, port: int) -> int:
    """Serve and open the viewer; returns the exit code. Ctrl+C or closing the window ends it."""
    try:
        server = make_server(run, tiles, port)
    except (ServerError, RunFolderError, ResourceError) as exc:
        print(f"cannot open the viewer: {exc}", file=sys.stderr)
        return 1
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    with server:
        thread.start()
        print(f"viewer at {server.url} (Ctrl+C to stop)", flush=True)
        try:
            if browser or not WINDOWS:
                webbrowser.open(server.url)
                while thread.is_alive():
                    thread.join(0.5)
            else:
                open_window(server.url)
        except NoWindowError as exc:
            print(
                f"cannot open a window: {exc}\nThe Microsoft Edge WebView2 runtime may be "
                "missing. Use lyrebird view --browser to open the default browser instead.",
                file=sys.stderr,
            )
            return 1
        except KeyboardInterrupt:
            print("stopped", flush=True)
        finally:
            server.shutdown()
    return 0
