"""Build the NTIA ITM reference implementation as a shared library (decision 0021).

Compiles the vendored, unmodified C++ source in ``third_party/ntia-itm``
(NTIA/ITS ITM release v1.4) into ``src/link_lyrebird/propagation/_native/``:
``libitm.so`` on Linux, ``itm.dll`` on Windows. link-lyrebird calls its exported
``ITM_P2P_TLS_Ex`` function through ctypes. The library is a build product:
it is git-ignored, built in development set-up and in CI, and bundled into
the frozen executable.

Compilers: g++ (Linux) or MSVC ``cl`` (Windows, from a Developer prompt or
CI's MSVC environment), with the same floating-point settings as the P.528
build (``tools/build_p528.py``): no fused multiply-adds.

The sources include their headers as ``"..\\include\\itm.h"``, a Windows
path. MSVC resolves it as written. For g++ the build writes one-line shim
headers into ``build/itm-shim/``, each named literally ``..\\include\\<name>``
(a backslash is an ordinary file-name character on Linux) and including the
real header by its absolute path, and puts that folder on the include path.
The vendored files are compiled exactly as published.

Usage::

    python tools/build_itm.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE = REPO_ROOT / "third_party" / "ntia-itm"
OUTPUT = REPO_ROOT / "src" / "link_lyrebird" / "propagation" / "_native"
SHIM = REPO_ROOT / "build" / "itm-shim"


def library_name() -> str:
    return "itm.dll" if sys.platform == "win32" else "libitm.so"


def sources() -> list[Path]:
    return sorted((SOURCE / "src").glob("*.cpp"))


def write_shims() -> Path:
    """Shim headers so that g++ finds ``"..\\include\\<name>"`` (see the module docstring)."""
    SHIM.mkdir(parents=True, exist_ok=True)
    for header in sorted((SOURCE / "include").glob("*.h")):
        shim = SHIM / f"..\\include\\{header.name}"
        shim.write_text(f'#include "{header.as_posix()}"\n', encoding="utf-8")
    return SHIM


def build() -> Path:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    target = OUTPUT / library_name()
    files = [str(p) for p in sources()]
    if sys.platform == "win32":
        cl = shutil.which("cl")
        if cl is None:
            raise SystemExit("cl (MSVC) not found: run from a Visual Studio developer prompt")
        objdir = REPO_ROOT / "build" / "itm-obj"
        objdir.mkdir(parents=True, exist_ok=True)
        command = [
            cl, "/nologo", "/LD", "/O2", "/EHsc", "/fp:precise", "/std:c++14",
            f"/Fo{objdir}\\", *files, f"/Fe{target}",
        ]  # fmt: skip
    else:
        gxx = shutil.which("g++")
        if gxx is None:
            raise SystemExit("g++ not found")
        shim = write_shims()
        command = [
            gxx, "-shared", "-fPIC", "-O2", "-std=c++14", "-ffp-contract=off",
            # The header marks exports with MSVC's __declspec(dllexport); on
            # other platforms the attribute is defined away and default
            # visibility exports the extern "C" functions.
            "-D__declspec(x)=",
            f"-I{shim}", *files, "-o", str(target),
        ]  # fmt: skip
    subprocess.run(command, check=True)
    print(f"built {target}")
    return target


if __name__ == "__main__":
    build()
