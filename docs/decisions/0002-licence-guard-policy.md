# 0002: Licence guard classification policy

- Status: accepted with an amendment (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 0

## Context

The design doc (section 15.1) and CLAUDE.md hard rule 10 forbid GPL and AGPL
dependencies in the core. They do not say how weak-copyleft licences or
packages with unclear metadata are treated. `tools/licence_guard.py` has to
decide both.

## Proposal

For the core dependency set, including transitive dependencies:

| Category | Examples | Verdict |
| --- | --- | --- |
| Permissive | MIT, BSD, Apache-2.0, ISC, PSF-2.0, Zlib, CC0-1.0 | pass |
| Weak copyleft | LGPL, MPL-2.0, EPL, CDDL | pass, reported as a warning in the inventory |
| Strong copyleft | GPL, AGPL, SSPL | fail |
| Unrecognised or missing | free-text licences the guard cannot classify | fail until reviewed |

Further rules:

- `A OR B` takes the less restrictive choice and `A AND B` the more restrictive.
  `X WITH exception` is classified as `X`. Exceptions are reviewed by a person,
  never assumed.
- Several `License ::` classifiers on one package are combined as AND, because
  the metadata cannot say whether they offer a choice.
- A reviewed override (`tools/licence_overrides.toml`) can settle a package's
  verdict, but only within the groups it names.
- A required dependency that is not installed fails the guard. It is never
  skipped.

## Open point for the owner

LGPL in a frozen bundle comes with obligations: the user must be able to
replace the library, and its notices must be shipped. If weak copyleft should
fail rather than warn, change `_verdict` in `tools/licence_guard.py` and its
unit tests.

## Owner review (2026-11-15)

Accepted, except that weak copyleft (LGPL, MPL, EPL, CDDL) **fails** in the
core instead of passing with a warning. A weak-copyleft package may enter the
core only through a reviewed entry in `tools/licence_overrides.toml` that
states why it is needed and what notice obligations follow. This closes
ISSUE-001.
