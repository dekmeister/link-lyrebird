# 0015: Project name and repository home

- Status: accepted (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: none (between stages 7 and 8)

## Decision

- The project is called **link-lyrebird**.
- The repository is `git@github.com:dekmeister/link-lyrebird.git`.

## Rename (done the same day, branch `fix/rename`)

The owner chose the import name `link_lyrebird` and the command `lyrebird`
(a hyphen is not valid in a Python import name). The working name `rflink`
was replaced everywhere:

- package `src/rflink` -> `src/link_lyrebird`; distribution name `link-lyrebird`;
- command `rflink` -> `lyrebird`; the frozen bundle is `dist/lyrebird/`;
- environment variables `RFLINK_*` -> `LYREBIRD_*`, including the opt-in
  `LYREBIRD_ONLINE_SERVICES` of CLAUDE.md rule 9 (the default is unchanged: off);
- persisted names that carried the old name: the two-cut method
  `lyrebird-two-cut-blend-1`, the pattern format tag `lyrebird-pattern`, and
  the Parquet metadata key `lyrebird_run_id`. Nothing had been released, so no
  file in the wild uses the old names;
- the manifest's software table key is now `link-lyrebird`, so run identifiers
  (a hash over the software versions, decision 0013) change for every
  scenario. The golden files were checked and updated only where this
  requires it (see the commit).

Past decision records keep their text, with the names updated so that commands
and paths still work.

No Git remote is configured in this clone. Adding one starts the CI rule in
CLAUDE.md: once the remote exists, the first CI run must pass on Windows and
Linux before any further merge (ISSUE-002, decision 0003). Only the owner
pushes.

## Open point

- Check that `link-lyrebird` is free on PyPI (the session had no network).
