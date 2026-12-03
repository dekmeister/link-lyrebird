"""Build the one-folder lyrebird executable bundle with PyInstaller.

Output: ``dist/lyrebird/`` containing ``lyrebird`` (``lyrebird.exe`` on Windows) and
``_internal/``. See docs/decisions/0001-freezing-tool.md.

With ``--online``, or with ``LYREBIRD_ONLINE_SERVICES`` set to ``on``, the bundle
holds the online viewer and goes to ``dist/lyrebird-online/`` instead, so the two
cannot be confused (decision 0024).

Usage::

    python tools/build_exe.py [--online]
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

import build_viewer

REPO_ROOT = Path(__file__).resolve().parent.parent


def bundle_name(chosen: str) -> str:
    """The folder under ``dist/`` for a viewer variant (decision 0024)."""
    return "lyrebird-online" if chosen == "online" else "lyrebird"


def main() -> int:
    from PyInstaller.__main__ import run  # type: ignore[import-untyped]  # build-time only

    parser = argparse.ArgumentParser(description="Build the lyrebird bundle.")
    parser.add_argument("--online", action="store_true", help="build the opt-in online viewer")
    online = parser.parse_args().online
    chosen = "online" if online else build_viewer.variant(os.environ)
    viewer = REPO_ROOT / "build" / f"viewer-{chosen}"  # never the copy a source checkout serves
    build_viewer.build(viewer, chosen)
    build = REPO_ROOT / "build" / "pyinstaller"
    native_dir = REPO_ROOT / "src" / "link_lyrebird" / "propagation" / "_native"
    win = sys.platform == "win32"
    destination = f"{os.pathsep}link_lyrebird/propagation/_native"
    natives = [
        (native_dir / ("p528.dll" if win else "libp528.so"), "tools/build_p528.py"),
        (native_dir / ("itm.dll" if win else "libitm.so"), "tools/build_itm.py"),
    ]
    for native, script in natives:
        if not native.is_file():
            print(f"{native} is missing: run python {script} first", file=sys.stderr)
            return 1
    run(
        [
            "--onedir",
            "--console",
            "--noconfirm",
            "--clean",
            "--name",
            "lyrebird",
            "--distpath",
            str(build / "dist"),  # moved to its own name below
            "--workpath",
            str(build),
            "--specpath",
            str(build),
            # link_lyrebird.results.parquet imports pyarrow through importlib (so the
            # core imports without it), which PyInstaller's analysis cannot see.
            "--hidden-import",
            "pyarrow.parquet",
            # cli/view.py imports pywebview by name, and only on Windows (decision 0025). The
            # hooks of pyinstaller-hooks-contrib add its WebView2 and .NET libraries.
            *(("--hidden-import", "webview") if win else ()),
            # matplotlib loads a file format's backend by name when it saves (decision 0023).
            *(
                arg
                for kind in ("agg", "pdf", "svg")
                for arg in ("--hidden-import", f"matplotlib.backends.backend_{kind}")
            ),
            # Test-only packages and window toolkits that optional imports would pull in.
            *(
                arg
                for name in ("pandas", "jsonschema", "tkinter", "_tkinter")
                for arg in ("--exclude-module", name)
            ),
            # rasterio and pyogrio (decision 0017) bundle their own GDAL and PROJ in
            # ``*.libs`` folders and carry gdal_data and proj_data next to the package;
            # pyinstaller-hooks-contrib has no hook for either, so collect everything.
            "--collect-all",
            "rasterio",
            "--collect-all",
            "pyogrio",
            "--add-data",
            f"{viewer}{os.pathsep}link_lyrebird/server/_viewer",
            # The P.528 and ITM reference implementations (decisions 0014, 0021), at
            # the place link_lyrebird.resources.native_library looks for them.
            *(arg for native, _ in natives for arg in ("--add-binary", f"{native}{destination}")),
            str(REPO_ROOT / "src" / "link_lyrebird" / "__main__.py"),
        ]
    )
    target = REPO_ROOT / "dist" / bundle_name(chosen)
    if target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(exist_ok=True)
    shutil.move(build / "dist" / "lyrebird", target)
    exe = target / ("lyrebird.exe" if win else "lyrebird")
    print(f"built {exe} ({chosen} viewer)")
    return 0 if exe.is_file() else 1


if __name__ == "__main__":
    sys.exit(main())
