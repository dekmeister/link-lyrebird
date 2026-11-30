# Modifications to the NTIA ITM reference implementation

Source: NTIA/ITS, "ITS Irregular Terrain Model (ITM)", release tag v1.4
(`Source code (zip)` from https://github.com/NTIA/itm/releases/tag/v1.4,
SHA-256 `db15d8773269a2aad2058fab6fbcf159440f8ffc869004ffb737b1921efe91f1`).
Vendored on 2026-11-30 for link-lyrebird (decision 0021). Only `include/`,
`src/`, `LICENSE.md`, `README.md` and `ERRORS_AND_WARNINGS.md` were copied;
the .NET wrapper, the command-line driver, the Visual Studio projects and the
example files were left out (the example inputs and outputs used as test
vectors are in `tests/data/ntia_itm/`).

As the NTIA licence (LICENSE.md) asks, every change is listed here with its
date and nature.

## Source changes

None. Every vendored file is byte for byte the v1.4 release;
`tests/propagation/test_itm_source.py` checks this against the release
archive in `reference_data/ntia/itm-1.4.zip`.

## Files added beside the release

- `LICENSE.master-2026-11-24.md` (added 2026-11-30): `LICENSE.md` from the
  NTIA/itm master branch after commit "Update LICENSE.md" (merged
  2026-11-24, pull request 27). It differs from the release's licence only in
  citing Title 17 of the United States Code instead of Title 15. It is kept so
  the corrected statement ships with the code; the terms are otherwise the
  same.
- `MODIFICATIONS.md`: this file.

## How it is built

`tools/build_itm.py` compiles the files as published. The sources include
their headers as `"..\include\itm.h"`; for g++ the build script writes
one-line shim headers named literally `..\include\<name>` in
`build/itm-shim/`, so no vendored file is edited. See the script's docstring.

## Later changes on master, not taken

The master branch is ahead of v1.4 by commits that add `const` to
declarations, fix comment typos and change the driver program; none changes
the computation. The release tag is used, as PLAN.md asks ("pinned to a
release"; decision 0021).
