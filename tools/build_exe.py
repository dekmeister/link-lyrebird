"""Build the one-folder rflink executable bundle with PyInstaller.

Output: ``dist/rflink/`` containing ``rflink`` (``rflink.exe`` on Windows) and
``_internal/``. See docs/decisions/0001-freezing-tool.md.

Usage::

    python tools/build_exe.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    from PyInstaller.__main__ import run  # type: ignore[import-untyped]  # build-time only

    build = REPO_ROOT / "build" / "pyinstaller"
    native = (
        REPO_ROOT
        / "src"
        / "rflink"
        / "propagation"
        / "_native"
        / ("p528.dll" if sys.platform == "win32" else "libp528.so")
    )
    if not native.is_file():
        print(f"{native} is missing: run python tools/build_p528.py first", file=sys.stderr)
        return 1
    run(
        [
            "--onedir",
            "--console",
            "--noconfirm",
            "--clean",
            "--name",
            "rflink",
            "--distpath",
            str(REPO_ROOT / "dist"),
            "--workpath",
            str(build),
            "--specpath",
            str(build),
            # rflink.results.parquet imports pyarrow through importlib (so the
            # core imports without it), which PyInstaller's analysis cannot see.
            "--hidden-import",
            "pyarrow.parquet",
            # The P.528 reference implementation (decision 0014), at the place
            # rflink.resources.native_library looks for it.
            "--add-binary",
            f"{native}{os.pathsep}rflink/propagation/_native",
            str(REPO_ROOT / "src" / "rflink" / "__main__.py"),
        ]
    )
    exe = REPO_ROOT / "dist" / "rflink" / ("rflink.exe" if sys.platform == "win32" else "rflink")
    print(f"built {exe}")
    return 0 if exe.is_file() else 1


if __name__ == "__main__":
    sys.exit(main())
