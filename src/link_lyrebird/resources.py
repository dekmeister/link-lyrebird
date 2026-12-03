"""Locating files that ship with link-lyrebird (CLAUDE.md rule 13: one resource helper).

Bundled files are found relative to the installed package, never relative to
the working directory, so the same code works from a source checkout, an
installed wheel and the frozen executable (where PyInstaller places the
package under its own folder). The install location may be read-only.
"""

from __future__ import annotations

from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent


class ResourceError(FileNotFoundError):
    """A bundled file is missing; the message says how to build or obtain it."""


def native_library(name: str, build: str = "python tools/build_p528.py (decision 0014)") -> Path:
    """Path of a native library built into ``link_lyrebird/propagation/_native``.

    ``build`` says how to build it, for the error message.
    """
    path = _PACKAGE / "propagation" / "_native" / name
    if not path.is_file():
        raise ResourceError(f"native library {name} not found at {path}; build it with {build}")
    return path


def viewer_bundle() -> Path:
    """Folder of the built viewer bundle (decision 0024)."""
    path = _PACKAGE / "server" / "_viewer"
    if not (path / "index.html").is_file():
        raise ResourceError(
            f"viewer bundle not found at {path}; build it with python tools/build_viewer.py"
        )
    return path
