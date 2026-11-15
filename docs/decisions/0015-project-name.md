# 0015: Project name and repository home

- Status: accepted (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: none (between stages 7 and 8)

## Decision

- The project is called **link-lyrebird**.
- The repository is `git@github.com:dekmeister/link-lyrebird.git`.

## Not yet done

The code still uses the working name `rflink`: the Python package
(`src/rflink`), the command (`rflink`), `pyproject.toml`, the README, the
docs, CLAUDE.md and the frozen bundle. A hyphen is not valid in a Python
import name, so the package name needs a choice (for example `link_lyrebird`)
and so does the command name. Renaming is mechanical but touches almost every
file, the frozen bundle's name and every `rflink` string in the manifest, so
it is proposed as its own change on a `fix/rename` branch, not made here.

No Git remote is configured in this clone. Adding one starts the CI rule in
CLAUDE.md: once the remote exists, the first CI run must pass on Windows and
Linux before any further merge (ISSUE-002, decision 0003). Only the owner
pushes.

## Open points before adopting the name fully

- Check that `link-lyrebird` is free on PyPI (the session had no network).
- Choose the import name and the command name.
