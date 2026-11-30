# 0018: First CI run and what it found

- Status: accepted (record of fact; no owner choice involved)
- Date: 2026-11-15
- Stage: none (between stages 7 and 8); closes ISSUE-002

## What happened

The repository `dekmeister/link-lyrebird` was created, `main` was pushed, and
CI ran for the first time (decision 0003 required it to pass on Windows and
Linux before any further merge). It took three runs on branch
`fix/ci-windows-msvc`:

1. **Run 1 (main):** Linux passed. Windows failed at the P.528 build: quoting
   `vcvars64.bat` through Git Bash's `cmd //c` passed the quote marks on
   literally. Fix: a native `cmd` step that finds Visual Studio with
   `vswhere` (both jobs).
2. **Run 2:** the MSVC build, ruff, mypy, the licence guard and 727 tests
   passed on Windows; two tests failed, both real defects:
   - a Windows absolute scenario path (`D:/data/dem.tif`) was treated as
     relative and joined onto the scenario folder (decision 0006 clarified);
   - piped CLI output used the locale code page (cp1252) instead of UTF-8,
     which cannot hold every path character; the CLI now writes UTF-8.
   Both have tests that fail without the fix, on Linux as well.
3. **Run 3:** everything green: lint, types and tests on both platforms,
   both frozen jobs (the Windows one runs from a folder with a space and
   non-ASCII characters, with the firewall step), and the verification matrix.

## Known limits of the green result

- CI has no `reference_data/`, so tests that need it skip there (the gate that
  fails on missing reference data, `--require-reference`, runs locally).
  Reference-data results on Windows are therefore not yet checked.
- The Windows firewall rule is created, but nothing shows that it blocks
  traffic (ISSUE-003).
- The sampled P.528 table check does not run in CI (owner's rule, decision
  0014), so the Windows MSVC build of P.528 is checked by the NTIA examples and
  the interpolation tests only.
- CI actions run on Node 20, which GitHub is retiring; the action versions
  will need updating.
