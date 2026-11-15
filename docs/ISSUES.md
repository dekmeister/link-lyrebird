# Issues

Open points found during development that need a decision, a check or later
work. Each issue has an identifier that commits and decisions can cite. When
an issue is settled, mark it closed with the date and where it was settled
(a decision, a commit or a stage). Do not delete closed issues.

Blocking questions that the plan already tracks stay in PLAN.md
("Open questions that block specific stages"). This file holds the rest.

| ID | Title | Status | Blocks |
| --- | --- | --- | --- |
| ISSUE-001 | LGPL and other weak-copyleft licences in the core | Open: guard policy settled 2026-11-15; certifi's place in the bundle awaits the owner | Stage 14 notices |
| ISSUE-002 | CI has never run; nothing tested on Windows | Open | The next merge after the GitHub repository exists |
| ISSUE-003 | Frozen-test firewall block is not proven to work | Open | Stage 0 CI exit criteria |
| ISSUE-004 | Requirement IDs depend on bullet order in the design doc | Closed 2026-11-15 (fix/requirement-registry) | None |
| ISSUE-005 | `build_exe.py --online` is documented but not implemented | Open: deferred | Stage 12 |
| ISSUE-006 | No dependency lock file to check the licence inventory against | Open: deferred | Stage 14 |
| ISSUE-007 | Design doc still marked draft, with Apache-2.0 "proposed" | Open: licence confirmed 2026-11-15; draft status and project name remain | None |
| ISSUE-008 | Architecture diagram lost when the design doc was exported | Open | None |
| ISSUE-009 | Verification matrix sorts IDs as text | Closed 2026-11-15 (fix/requirement-registry) | None |
| ISSUE-010 | ETRS89, NAD83 and other datums needing a coordinate epoch are rejected | Open: deferred beyond v1 (owner, 2026-11-15) | Users of those datums |

## ISSUE-001: LGPL and other weak-copyleft licences in the core

Raised 2026-11-15, Stage 0.

The design doc forbids GPL and AGPL in the core but says nothing about LGPL,
MPL, EPL or CDDL. The licence guard currently passes them with a warning
(decision 0002, proposed). In a frozen bundle, LGPL comes with obligations:
the user must be able to replace the library, and its notices must be shipped.

Decision needed: keep it as a warning, or make weak copyleft fail in the core
unless a reviewed override allows it.

Update 2026-11-15, Stage 2: the question is now concrete. pyproj (MIT)
depends on certifi (MPL-2.0), a CA certificate bundle that pyproj uses only
for network grid downloads, which rflink switches off. The guard passes it
with a warning and it is in the frozen bundle. MPL-2.0 is file-level
copyleft: shipping it unmodified needs its licence notice and a pointer to its
source. Options: accept with a reviewed override and a notice in Stage 14, or
try to exclude certifi from the bundle (check that pyproj imports cleanly
without it first). Changing it means editing `_verdict` in
`tools/licence_guard.py` and its tests, and accepting or revising decision 0002.

Update 2026-11-15, owner review: weak copyleft now fails in the core unless
a reviewed override allows it (decision 0002, amended). certifi has a
reviewed override. The owner asked for certifi to be left out of the offline
bundle, but pyproj imports it unconditionally (`pyproj/__init__.py` imports
`pyproj.network`, which imports certifi and calls `certifi.where()`), so
leaving it out breaks `import pyproj`. Replacing it in the bundle with a stub
would change how a bundled module is located, which needs the owner's
agreement (CLAUDE.md). Until then certifi stays in the bundle unmodified.

## ISSUE-002: CI has never run; nothing tested on Windows

Raised 2026-11-15, Stage 0. See decision 0003.

Stages are merged on local Linux checks until the GitHub repository exists.
`.github/workflows/ci.yml` has never run. Windows is the delivery target, and
the Windows frozen job, path handling and the PowerShell firewall step are all
untested. The first CI run must pass on both platforms before any further
merge.

## ISSUE-003: Frozen-test firewall block is not proven to work

Raised 2026-11-15, Stage 0.

On Windows, CI blocks outbound traffic for the copied `rflink.exe` with a
firewall rule that names its exact path. Nothing checks that the rule
actually blocks traffic, so a wrong path would leave the executable online
without any test failing. The Stage 0 executable makes no network calls, so
this does not matter yet. It will matter from Stage 12, when the server runs
from the executable.

Proposal: add a frozen-only diagnostic command, or a test build of the
executable, that attempts a connection to a TEST-NET address, and assert that
it fails. Alternatively, check from PowerShell that the rule's program path
matches the copied executable.

## ISSUE-004: Requirement IDs depend on bullet order in the design doc

Raised 2026-11-15, while recording decision 0004.

IDs such as `CONV-12.7-06` mean "the sixth statement in section 12.7". If a
bullet is inserted above an existing one, every later ID silently refers to a
different statement. The registry (`docs/requirements.toml`) stores the
statement text, but nothing compares that text with the design doc.

Proposal: a unit test that checks each registered statement still appears
verbatim in `docs/conventions-architecture.md`, under the section its ID
names. Until then, edit the design doc by extending existing bullets or
appending new ones at the end of a section.

Closed 2026-11-15 on branch `fix/requirement-registry`.
`tools/verification_matrix.py` now fails when a registered statement is not
found, as a verbatim excerpt, in the section its identifier names (ignoring
only Markdown emphasis, backslash escapes, case and white space), and when an
identifier's section disagrees with its `section` field. The unit test
`test_project_registry_matches_design_doc` runs the check on every test run.
Two Stage 0 entries were abridged with a full stop where the design doc
sentence continues; they are now verbatim excerpts. Inserting a bullet above
a registered one still changes which number a statement "should" have, but
the registry keeps pointing at the right text, which is what matters.

## ISSUE-005: `build_exe.py --online` is documented but not implemented

Raised 2026-11-15, Stage 0.

CLAUDE.md lists `python tools/build_exe.py --online`. The online viewer
bundle belongs to Stage 12, so the option does not exist yet, and passing it
gives an argparse error. Implement it in Stage 12 together with the
`RFLINK_ONLINE_SERVICES` build option.

## ISSUE-006: No dependency lock file to check the licence inventory against

Raised 2026-11-15, Stage 0.

The licence guard reads whatever is installed, and `pyproject.toml` holds
only lower bounds. Stage 14 requires the licence inventory to match a lock
file. Choose a lock mechanism (for example `uv lock` or `pip-compile`; check
the tool's licence first) before dependencies multiply, ideally in Stage 2
when PROJ and GDAL arrive.

## ISSUE-007: Design doc still marked draft, with Apache-2.0 "proposed"

Raised 2026-11-15, Stage 0.

`docs/conventions-architecture.md` says "Status: draft for review" and lists
the licence as "Apache-2.0 (proposed)". The repository already ships an
Apache-2.0 `LICENSE`. Decide whether the doc should now be marked accepted
and the licence confirmed. Section 16 also still lists open questions,
including the project name and repository home.

Update 2026-11-15: the owner confirmed Apache-2.0 (decision 0005), and the
design doc now says so. Marking the doc accepted and naming the project
remain open.

## ISSUE-008: Architecture diagram lost when the design doc was exported

Raised 2026-11-15, Stage 0.

Section 8 of the design doc contains the placeholder
"[embedded content: architecture · inputs, core pipeline, run folder, viewer]"
where the original document had a diagram. Re-create the diagram in the
repository (for example as a Mermaid block or an SVG), or drop the
placeholder.

## ISSUE-009: Verification matrix sorts IDs as text

Raised 2026-11-15, Stage 0.

Within a stage, `docs/verification-status.md` orders rows by string, so
`CONV-12.7-02` sorts before `CONV-2-07`. This is cosmetic. Fix it by sorting
on the numeric parts of the section.

Closed 2026-11-15 on branch `fix/requirement-registry`: rows are ordered by
stage, then numerically by section and statement number.

## ISSUE-010: ETRS89, NAD83 and other datums needing a coordinate epoch are rejected

Raised 2026-11-15, Stage 2. See decision 0007.

PROJ's transformations from ETRS89 or NAD83 to WGS 84, ITRF2014 or GDA2020
are either null operations with 1 m or worse accuracy, or time-dependent
Helmert transformations that need a coordinate epoch. rflink refuses both,
so data in those datums must be transformed before use. Supporting them
needs an optional coordinate epoch on positions and logs (for example
`crs_epoch: 2026.4`) passed to PROJ, and a test against a published
transformation example. Decide whether v1 needs this.

Update 2026-11-15: the owner deferred this beyond v1. It stays open as a
known gap; design doc section 4.2 records it.
