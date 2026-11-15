# 0001: PyInstaller as the freezing tool for the Windows executable

- Status: accepted
- Date: 2026-11-15
- Stage: 0
- Resolves: PLAN.md open question "Freezing tool for the Windows executable"

## Context

The Windows deliverable is a one-folder bundle containing `lyrebird.exe`
(design doc section 12.7). The freezing tool is a build-time tool, not a core
dependency, but its licence must permit distributing the bundle under
Apache-2.0. The native geospatial stack (GDAL, PROJ, pyproj, rasterio), which
arrives from Stage 2, is the main packaging risk.

## Options considered

| Tool | Licence | Notes |
| --- | --- | --- |
| PyInstaller | GPL-2.0-or-later with bootloader exception | Mature one-folder mode; community hooks cover the geospatial stack's data files |
| Nuitka | Apache-2.0 | Compiles to C; needs a C compiler on the runner; slow builds; less proven with GDAL and PROJ data files |
| cx_Freeze | PSF-style permissive | One-folder mode; fewer ready-made hooks for the native stack |

## Decision

Use PyInstaller in one-folder (`--onedir`) mode, through `tools/build_exe.py`.
It is installed only through the `freeze` optional dependency group and is
never imported by `src/link_lyrebird`.

## Licence review

Read from the files shipped in the installed wheels:

- `pyinstaller` 6.22.3, `COPYING.txt`: PyInstaller is GPL-2.0-or-later, with a
  "Bootloader Exception" that gives "unlimited permission to link or embed
  compiled bootloader and related files into combinations with other
  programs, and to distribute those combinations without any restriction
  coming from the use of those files". Run-time hooks and the additional
  run-time modules embedded in the executable are Apache-2.0.
- `pyinstaller-hooks-contrib` 2026.10, `LICENSE`: standard hooks are
  GPL-2.0-or-later and run only at build time; run-time hooks, which are
  bundled into executables, are Apache-2.0.

So nothing GPL-only is embedded in the bundle, and the bundle may be
distributed under Apache-2.0. The licence guard records both packages as
reviewed overrides that are valid only in the `build` group
(`tools/licence_overrides.toml`). If either were added to the core
dependencies, the guard would fail.

The review must be repeated when the pinned PyInstaller major version changes.

## Consequences

- `python tools/build_exe.py` produces `dist/lyrebird/` containing the
  executable and an `_internal/` folder.
- One-file mode is not used (design doc section 12.7: a single-file executable
  unpacks to a temporary folder on every start and is blocked more often by
  security tooling).
- Later stages add PyInstaller hooks or data-file collection for GDAL, PROJ
  and propagation libraries, each proven by a `frozen` test.
