"""Build the viewer bundle the server sends to the browser (design doc 12.6; decision 0025).

Output: ``src/link_lyrebird/server/_viewer/`` (git-ignored), replaced whole.

Needs Node.js and the packages of ``viewer/package-lock.json``; run ``npm ci`` in
``viewer/`` first. Nothing is downloaded here.

The bundle is the default, offline one unless ``LYREBIRD_ONLINE_SERVICES`` is
exactly ``on``. Unset, empty or any other value gives the default, from which
``viewer/bundle.mjs`` removes every online service of CesiumJS. The build fails
if the default bundle still holds a web address or an access token, or if the
online bundle holds an access token.

Usage::

    python tools/build_viewer.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VIEWER = REPO_ROOT / "viewer"
OPTION = "LYREBIRD_ONLINE_SERVICES"
ONLINE_VALUE = "on"
OUTPUT = REPO_ROOT / "src" / "link_lyrebird" / "server" / "_viewer"


def variant(environ: Mapping[str, str]) -> str:
    """``online`` only for the one documented value of the option; otherwise ``default``."""
    return "online" if environ.get(OPTION) == ONLINE_VALUE else "default"


class BuildError(Exception):
    """The bundle cannot be built, or it holds something it must not."""


_TOKEN = re.compile(rb"eyJ[A-Za-z0-9_-]{10}")
"""The start of a JSON Web Token, the form of a Cesium ion access token."""
_HTTP = re.compile(rb"http://[A-Za-z0-9._-]+[^\s\"'`]*")
_NAMESPACES = (b"http://www.w3.org/", b"http://tms.osgeo.org/1.0.0")
"""Names of XML vocabularies. They look like addresses, and nothing requests them."""


def scan(bundle: Path, chosen: str) -> list[str]:
    """What the bundle holds that it must not, as messages; empty if it is clean."""
    problems = []
    for path in sorted(p for p in bundle.rglob("*") if p.is_file()):
        data = path.read_bytes()
        name = path.relative_to(bundle).as_posix()
        if _TOKEN.search(data):
            problems.append(f"{name}: an access token")
        if chosen == "online":
            continue
        if b"https://" in data:
            problems.append(f"{name}: an https address")
        problems += [
            f"{name}: {found.decode()}"
            for found in sorted(set(_HTTP.findall(data)))
            if not found.startswith(_NAMESPACES)
        ]
    return problems


def build(output: Path, chosen: str) -> None:
    node = shutil.which("node")
    if node is None:
        raise BuildError("Node.js was not found; it is needed to build the viewer")
    if not (VIEWER / "node_modules" / "esbuild").is_dir():
        raise BuildError(f"the viewer's packages are not installed; run npm ci in {VIEWER}")
    if output.exists():
        shutil.rmtree(output)
    result = subprocess.run(
        [node, str(VIEWER / "bundle.mjs"), chosen, str(output)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        raise BuildError(f"the viewer does not build:\n{result.stdout}{result.stderr}")
    if chosen == "online":
        shutil.copytree(VIEWER / "online", output, dirs_exist_ok=True)
    (output / "build.json").write_text(
        json.dumps({"variant": chosen}) + "\n", encoding="utf-8", newline="\n"
    )
    problems = scan(output, chosen)
    if problems:
        shutil.rmtree(output)  # never leave a bundle that must not be served
        raise BuildError(f"the {chosen} bundle holds:\n  " + "\n  ".join(problems))


def main() -> int:
    chosen = variant(os.environ)
    try:
        build(OUTPUT, chosen)
    except BuildError as exc:
        print(f"cannot build the viewer: {exc}", file=sys.stderr)
        return 1
    print(f"built the {chosen} viewer bundle in {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
