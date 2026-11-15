# 0016: Dependency lock file (`uv.lock`)

- Status: accepted (project owner delegated the choice and the go-ahead, 2026-11-15)
- Date: 2026-11-15
- Stage: none (between stages 7 and 8); closes ISSUE-006

## Context

The licence guard read whatever was installed, and `pyproject.toml` holds only
lower bounds, so the licence inventory could describe a different set of
packages from the one that was tested. PLAN.md Stage 14 requires the
inventory to match a lock file.

## Decision

- **Tool: uv** (`uv lock`). Its licence is MIT OR Apache-2.0 (PyPI metadata for
  uv 0.13.8, read 2026-11-15). It is a development tool, not a dependency of
  the core, and is not in the bundle. CI pins it (`uv==0.13.8`).
- **One universal `uv.lock`**, committed, with hashes. It resolves for Windows
  and Linux together (Windows-only packages such as `pywin32-ctypes` carry
  markers), which `pip-compile` cannot do in one file. It records
  `requires-python` as 3.12 only, as `pyproject.toml` does.
- **CI installs from the lock**, not from the latest versions:
  `uv lock --check`, then `uv export --frozen` to a hashed requirements file,
  `pip install --require-hashes`, then the project itself with `--no-deps`.
  Installing the latest versions would make the guard fail whenever a package
  released a new version.
- **The licence guard checks the lock** (`tools/licence_guard.py`): every
  distribution it reports must be in `uv.lock` at the installed version; a
  missing or unreadable lock file fails; `--no-lock` skips the check. Packages
  the lock holds only for another platform are not installed, so not
  reported, and not checked.
- `pyproject.toml` keeps its lower bounds. Updating a dependency is `uv lock
  --upgrade-package NAME`, a reviewed change to `uv.lock`, followed by the
  licence guard.

## Checked

The lock was resolved fresh from `pyproject.toml` (39 packages). The versions
installed in the development environment equal the locked ones exactly, apart
from four packages that the lock holds only for Windows or macOS (`colorama`,
`pefile`, `pywin32-ctypes`, `macholib`). The CI install steps are new and have
not run (ISSUE-002); the first CI run is their test.

## Consequences

- CLAUDE.md's command list gains `uv lock` and `uv lock --check`.
- After changing `[project] dependencies` or an extra, run `uv lock` and
  commit `uv.lock`, or CI's `uv lock --check` fails.
