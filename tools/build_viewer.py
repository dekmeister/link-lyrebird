"""Build the viewer bundle the server sends to the browser (design doc 12.6; decision 0024).

Output: ``src/link_lyrebird/server/_viewer/`` (git-ignored), replaced whole.

The bundle is the default, offline one unless ``LYREBIRD_ONLINE_SERVICES`` is
exactly ``on``. Unset, empty or any other value gives the default. Files under
``viewer/online`` are copied only into the online bundle, so the default holds no
online address.

Usage::

    python tools/build_viewer.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OPTION = "LYREBIRD_ONLINE_SERVICES"
ONLINE_VALUE = "on"
OUTPUT = REPO_ROOT / "src" / "link_lyrebird" / "server" / "_viewer"


def variant(environ: Mapping[str, str]) -> str:
    """``online`` only for the one documented value of the option; otherwise ``default``."""
    return "online" if environ.get(OPTION) == ONLINE_VALUE else "default"


def build(output: Path, chosen: str) -> None:
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(REPO_ROOT / "viewer" / "default", output)
    if chosen == "online":
        shutil.copytree(REPO_ROOT / "viewer" / "online", output, dirs_exist_ok=True)
    (output / "build.json").write_text(
        json.dumps({"variant": chosen}) + "\n", encoding="utf-8", newline="\n"
    )


def main() -> int:
    chosen = variant(os.environ)
    build(OUTPUT, chosen)
    print(f"built the {chosen} viewer bundle in {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
