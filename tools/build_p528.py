"""Build the NTIA P.528-5 reference implementation as a shared library (decision 0014).

Compiles the vendored, unmodified-except-as-listed C++ source in
``third_party/ntia-p528`` into ``src/link_lyrebird/propagation/_native/``:
``libp528.so`` on Linux, ``p528.dll`` on Windows. link-lyrebird calls its exported
``P528`` function through ctypes. The library is a build product: it is
git-ignored, built in development set-up and in CI, and bundled into the
frozen executable.

Compilers: g++ (Linux) or MSVC ``cl`` (Windows, from a Developer prompt or
CI's MSVC environment). Floating-point contraction is disabled so that the
build does not fuse multiply-adds, keeping results close to the reference
build (Visual Studio 2019, which generated the ITU data tables).

Usage::

    python tools/build_p528.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE = REPO_ROOT / "third_party" / "ntia-p528"
OUTPUT = REPO_ROOT / "src" / "link_lyrebird" / "propagation" / "_native"


def library_name() -> str:
    return "p528.dll" if sys.platform == "win32" else "libp528.so"


def sources() -> list[Path]:
    return sorted(
        path for sub in ("p528", "p676", "p835") for path in (SOURCE / "src" / sub).glob("*.cpp")
    )


def build() -> Path:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    target = OUTPUT / library_name()
    files = [str(p) for p in sources()]
    if sys.platform == "win32":
        cl = shutil.which("cl")
        if cl is None:
            raise SystemExit("cl (MSVC) not found: run from a Visual Studio developer prompt")
        objdir = REPO_ROOT / "build" / "p528-obj"
        objdir.mkdir(parents=True, exist_ok=True)
        command = [
            cl, "/nologo", "/LD", "/O2", "/EHsc", "/fp:precise", "/std:c++14",
            f"/I{SOURCE / 'include'}", f"/Fo{objdir}\\", *files, f"/Fe{target}",
        ]  # fmt: skip
    else:
        gxx = shutil.which("g++")
        if gxx is None:
            raise SystemExit("g++ not found")
        command = [
            gxx, "-shared", "-fPIC", "-O2", "-std=c++14", "-ffp-contract=off",
            # The header marks exports with MSVC's __declspec(dllexport); on
            # other platforms the attribute is defined away and default
            # visibility exports the extern "C" functions.
            "-D__declspec(x)=",
            # MSVC's headers bring in <cmath> through <vector>/<algorithm>;
            # libstdc++'s do not, so it is included explicitly.
            "-include", "cmath",
            f"-I{SOURCE / 'include'}", *files, "-o", str(target),
        ]  # fmt: skip
    subprocess.run(command, check=True)
    print(f"built {target}")
    return target


if __name__ == "__main__":
    build()
