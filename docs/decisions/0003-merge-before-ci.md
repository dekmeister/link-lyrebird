# 0003: Merge stages while CI exit criteria are deferred

- Status: accepted (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 0 onward, until the GitHub repository exists

## Context

The stage gate (PLAN.md, "Stage gate rules") requires every exit criterion
to pass in CI on Windows and Linux. There is no GitHub repository yet, so CI
cannot run. Stage 0's criterion "CI passes on a clean clone on both
platforms" and the Windows `frozen` check therefore cannot be met yet.

## Decision

The owner chose to merge Stage 0 into `main` and continue development before
the repository exists. Until then, a stage is merged when every check passes
locally on Linux: lint, types, the full suite with `--require-reference`,
coverage, both guards, and the `frozen` check against a locally built Linux
bundle.

## Consequences

- PLAN.md's Status table marks such stages "Merged; CI pending", not "Complete".
- When the remote exists, the first CI run must pass on Windows and Linux,
  including the Windows `frozen` job, before any further merge. Windows-only
  problems found then are fixed on `fix/` branches.
- `docs/verification-status.md` is generated from Linux reports only until
  CI reports are available.
