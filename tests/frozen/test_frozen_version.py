"""Stage 0 frozen check (PLAN.md, "Windows executable track").

``lyrebird --version`` runs from the built one-folder bundle after it is copied
to a path containing spaces and non-ASCII characters, with a PATH that
contains no Python interpreter and no Python environment variables.

``LYREBIRD_FROZEN_WORKDIR`` (used by CI) fixes the parent of the install folder,
so a firewall rule can block the copied executable by its exact path. The
install folder inside it must not already exist.
"""

import os
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest

# Expected value: the version in the installed distribution metadata of the
# source tree the bundle was built from.
EXPECTED = f"lyrebird {metadata.version('link-lyrebird')}"


def _isolated_env(empty_dir: Path) -> dict[str, str]:
    env = {"PATH": str(empty_dir)}
    if sys.platform == "win32":
        # Windows needs these to start any process; none of them points at Python.
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP"):
            if name in os.environ:
                env[name] = os.environ[name]
    return env


@pytest.mark.frozen
@pytest.mark.req("CONV-12.7-02")
@pytest.mark.req("CONV-12.7-06")
def test_version_from_path_with_spaces_without_python(frozen_exe: Path, tmp_path: Path) -> None:
    bundle = frozen_exe.parent
    assert (bundle / "_internal").is_dir(), f"not a one-folder bundle: {bundle}"

    workdir = Path(os.environ.get("LYREBIRD_FROZEN_WORKDIR") or tmp_path)
    install = workdir / "Program Files Test" / "lyrebird ünïcødé"
    assert " " in str(install)
    assert not install.exists(), f"install folder already exists: {install}"
    shutil.copytree(bundle, install)
    exe = install / frozen_exe.name

    empty = tmp_path / "empty path"
    empty.mkdir()
    env = _isolated_env(empty)
    for name in ("python", "python3", "py"):
        assert shutil.which(name, path=env["PATH"]) is None

    result = subprocess.run(
        [str(exe), "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=empty,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == EXPECTED
