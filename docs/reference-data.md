# Reference data

Reference material that may not be redistributed lives in `reference_data/`
at the repository root (git-ignored) or in the folder named by
`$RFLINK_REFERENCE_DATA`. Tests reach it through the `reference_data` pytest
fixture, which skips with the source shown below when a file is absent.
`pytest --require-reference` turns those skips into failures (stage gate).

Each entry lists the path under `reference_data/`, where to obtain the file,
its SHA-256 hash, and the stage and tests that use it.

| Path | Source | SHA-256 | Used by |
| --- | --- | --- | --- |
| (none yet) | | | |

Entries are added by the stage that first needs them (Stage 2 onward).
