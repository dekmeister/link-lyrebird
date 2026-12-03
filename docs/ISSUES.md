# Issues

Open points found during development that need a decision, a check or later
work. Each issue has an identifier that commits and decisions can cite. When
an issue is settled, mark it closed with the date and where it was settled
(a decision, a commit or a stage). Do not delete closed issues.

Blocking questions that the plan already tracks stay in PLAN.md
("Open questions that block specific stages"). This file holds the rest.

| ID | Title | Status | Blocks |
| --- | --- | --- | --- |
| ISSUE-001 | LGPL and other weak-copyleft licences in the core | Closed 2026-11-15 (owner): certifi stays in the bundle with the MPL-2.0 notice; the notice itself is Stage 14 work | Stage 14 notices |
| ISSUE-002 | CI has never run; nothing tested on Windows | Closed 2026-11-15: first green run on both platforms (decision 0018) | None |
| ISSUE-003 | Frozen-test firewall block is not proven to work | Open in part: CI checks that the rule names the executable the tests ran and is active (Stage 12); whether it blocks traffic is still not tested | None |
| ISSUE-004 | Requirement IDs depend on bullet order in the design doc | Closed 2026-11-15 (fix/requirement-registry) | None |
| ISSUE-005 | `build_exe.py --online` is documented but not implemented | Closed 2026-12-03 (Stage 12, decision 0024) | None |
| ISSUE-006 | No dependency lock file to check the licence inventory against | Closed 2026-11-15 (fix/lock-file, decision 0016) | None |
| ISSUE-007 | Design doc still marked draft, with Apache-2.0 "proposed" | Closed 2026-11-15: licence confirmed, design doc accepted, project named link-lyrebird (decision 0015). The code rename is not done | None |
| ISSUE-008 | Architecture diagram lost when the design doc was exported | Closed 2026-11-15 (docs/owner-review-2026-11-15) | None |
| ISSUE-009 | Verification matrix sorts IDs as text | Closed 2026-11-15 (fix/requirement-registry) | None |
| ISSUE-010 | ETRS89, NAD83 and other datums needing a coordinate epoch are rejected | Open: deferred beyond v1 (owner, 2026-11-15) | Users of those datums |
| ISSUE-011 | HFSS FFD pattern adapter and complex-field patterns | Open: reader built (decision 0020); adapter needs a dipole export, an installed-antenna export and owner rulings | Antenna work for real HFSS patterns |
| ISSUE-012 | Heights given to P.528 in the composite: chosen "for now", unvalidated | Open: fitted surface chosen 2026-11-30 (owner, decision 0019) pending measured data | Revisit at Stage 11 |
| ISSUE-013 | Stored path profiles are full size | Open: full profiles chosen as a simple start (owner, 2026-12-03) | None |
| ISSUE-014 | No envelopes of measured values | Closed 2026-12-03 (Stage 13, decision 0025): the envelopes hold measured values | None |
| ISSUE-015 | The hosts that serve Cesium ion assets are not confirmed | Open: online terrain does not load with a real token until they are listed | Use of the online build |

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
for network grid downloads, which link-lyrebird switches off. The guard passes it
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

Closed 2026-11-15 (owner): keep certifi in the bundle, unmodified, with the
MPL-2.0 notice for now. The stub option is dropped. Stage 14 must ship
certifi's licence text and a pointer to its source (the PLAN.md notices
criterion and its `unit` test cover this). If the bundle is ever rebuilt
without pyproj's network module, revisit.

## ISSUE-002: CI has never run; nothing tested on Windows

Raised 2026-11-15, Stage 0. See decision 0003.

Stages are merged on local Linux checks until the GitHub repository exists.
`.github/workflows/ci.yml` has never run. Windows is the delivery target, and
the Windows frozen job, path handling and the PowerShell firewall step are all
untested. The first CI run must pass on both platforms before any further
merge.

Closed 2026-11-15. The repository exists and CI is green on Windows and Linux,
including both frozen jobs (decision 0018). The first run found two Windows
defects, now fixed, and one CI step that needed rewriting.

## ISSUE-003: Frozen-test firewall block is not proven to work

Raised 2026-11-15, Stage 0.

On Windows, CI blocks outbound traffic for the copied `lyrebird.exe` with a
firewall rule that names its exact path. Nothing checks that the rule
actually blocks traffic, so a wrong path would leave the executable online
without any test failing. The Stage 0 executable makes no network calls, so
this does not matter yet. It will matter from Stage 12, when the server runs
from the executable.

Proposal: add a frozen-only diagnostic command, or a test build of the
executable, that attempts a connection to a TEST-NET address, and assert that
it fails. Alternatively, check from PowerShell that the rule's program path
matches the copied executable.

Update 2026-12-03, Stage 12: the Windows frozen CI job now checks, after the
tests, that the copied executable exists, that the rule names that path and that
the rule is enabled and blocks. It sends no traffic, so it proves the path, not
the blocking. A command that tries a connection was not added to the product; that
needs the owner's agreement.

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
`LYREBIRD_ONLINE_SERVICES` build option.

Closed 2026-12-03 in Stage 12: `--online` writes `dist/lyrebird-online/`
(decision 0024).

## ISSUE-006: No dependency lock file to check the licence inventory against

Raised 2026-11-15, Stage 0.

The licence guard reads whatever is installed, and `pyproject.toml` holds
only lower bounds. Stage 14 requires the licence inventory to match a lock
file. Choose a lock mechanism (for example `uv lock` or `pip-compile`; check
the tool's licence first) before dependencies multiply, ideally in Stage 2
when PROJ and GDAL arrive.

Recommendation, 2026-11-15: use `uv lock`. It writes one universal
`uv.lock`, with hashes, that resolves for Windows and Linux together.
`pip-compile` writes one file per platform, which is awkward when Windows
is the delivery target and CI runs on both. uv is already on the owner's
machine and is a development tool, not a dependency of the core. Its
licence (MIT or Apache-2.0, as I recall) should be confirmed from the
installed package before adoption. Plan: a small `fix/lock-file` branch
before Stage 8 adds dependencies; commit `uv.lock`; teach
`tools/licence_guard.py` to fail when the installed set differs from the
lock; keep `pyproject.toml` lower bounds as they are. Waiting for the owner's
go-ahead.

Closed 2026-11-15 on branch `fix/lock-file` (decision 0016): `uv.lock` is
committed, the licence guard checks the installed packages against it, and
CI installs from it. uv's licence was confirmed as MIT OR Apache-2.0 from its
PyPI metadata.

## ISSUE-007: Design doc still marked draft, with Apache-2.0 "proposed"

Raised 2026-11-15, Stage 0.

`docs/conventions-architecture.md` says "Status: draft for review" and lists
the licence as "Apache-2.0 (proposed)". The repository already ships an
Apache-2.0 `LICENSE`. Decide whether the doc should now be marked accepted
and the licence confirmed. Section 16 also still lists open questions,
including the project name and repository home.

Update 2026-11-15: the owner confirmed Apache-2.0 (decision 0005), and the
design doc now says so. The owner also accepted the design doc, and its
status line now says so. The owner chose the name link-lyrebird and the
repository `github.com/dekmeister/link-lyrebird` (decision 0015), which closes
this issue. The package and command were renamed from the working name `link-lyrebird`
to `link_lyrebird` and `lyrebird` the same day.

## ISSUE-008: Architecture diagram lost when the design doc was exported

Raised 2026-11-15, Stage 0.

Section 8 of the design doc contains the placeholder
"[embedded content: architecture · inputs, core pipeline, run folder, viewer]"
where the original document had a diagram. Re-create the diagram in the
repository (for example as a Mermaid block or an SVG), or drop the
placeholder.

Closed 2026-11-15: the owner saved the design doc as
`docs/conventions-architecture.pdf`, which still holds the diagram. It was
extracted from page 11 as `docs/architecture.png` (1344 by 876 pixels) and
section 8 now references it. A PNG does not diff well; if the diagram is
redrawn later, an SVG would be better. The PDF is the owner's export of the
earlier draft, so it is not committed.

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
Helmert transformations that need a coordinate epoch. link-lyrebird refuses both,
so data in those datums must be transformed before use. Supporting them
needs an optional coordinate epoch on positions and logs (for example
`crs_epoch: 2026.4`) passed to PROJ, and a test against a published
transformation example. Decide whether v1 needs this.

Update 2026-11-15: the owner deferred this beyond v1. It stays open as a
known gap; design doc section 4.2 records it.

## ISSUE-011: HFSS FFD pattern adapter and complex-field patterns

Raised 2026-11-15, Stage 5 follow-up. See decision 0012.

The owner's main source of antenna patterns is HFSS far-field files (FFD).
Stage 5 reads only link-lyrebird's own CSV layouts. An FFD adapter is the next
pattern work. It is not started because the format must not be written from
memory (CLAUDE.md, "Implementing standards") and because the file raises
three convention questions.

Update 2026-11-15: the owner has no `.ffd` files on hand, so the first one has
to be exported from HFSS. Nothing in the repository can stand in for it, and
no file may be invented. The adapter waits for that export.

Needed from the owner:

1. A sample `.ffd` file, ideally two: one from a simple antenna with a known
   answer (a dipole, with its HFSS project settings noted), and one real
   installed antenna. Put them in `reference_data/` (git-ignored).
2. The HFSS version, and how the far-field setup was exported: the sphere
   (theta and phi ranges and steps), the frequencies, and the coordinate
   system the antenna was exported in.
3. How HFSS normalises the exported field for the owner's setup (a stated
   input power, accepted or incident). Absolute gain depends on it, and the
   ISSUE needs the HFSS documentation text or a dipole sample that fixes it.

Questions for the owner to rule on once the sample exists (each is a
convention change, so the implementer proposes and does not decide):

- **Complex fields.** FFD holds complex E-theta and E-phi. Using them gives
  the true polarisation ellipse in every direction, which would replace the
  nominal polarisation plus cross-polar cap (design doc 5.4) for these
  antennas. Proposal: a new pattern kind, `field-3d`, alongside the dB
  patterns, with the cap rule used only for dB patterns.
- **Interpolation.** Design doc 5.1 interpolates gain bilinearly in dB.
  Interpolating complex values is unsafe where the phase wraps or changes
  quickly. Proposal: interpolate magnitude in dB and the polarisation state
  from unit-normalised components, never raw phase across a cell, and flag
  grids too coarse for it.
- **Frames.** Map HFSS's theta and phi to the antenna frame of design doc 5.1
  with an asymmetric-pattern test, as 5.1 already requires, and a documented
  rotation key for exports taken in a rotated HFSS coordinate system.
- **Poles.** FEM noise may exceed the 0.01 dB pole tolerance of decision
  0012. Tune the tolerance against the real files, not by guess.
- **Several frequencies per file.** FFD carries a frequency list. Map it onto
  the frequency tags of design doc 5.1.

Also add the `frozen` test for the new file format (CLAUDE.md, testing rules).

Update 2026-11-30: a reader exists (decision 0020, accepted by the owner;
merged from branch `stage-5-ffd`). `link_lyrebird.ingest.hfss_ffd.read_ffd` turns an `.ffd` file
into a validated `FfdFile`: theta and phi axes as stored, frequencies (or
`None` when the file has none), and complex `r_e_theta_v`, `r_e_phi_v` per
frequency. It is tested on hand-written synthetic files and on four public
HFSS exports from ansys/pyaedt (MIT; docs/reference-data.md). It does not
convert to gain, map frames, interpolate or reach a scenario.

What the samples settled:
- Loop order: phi fastest. Two physical identities hold to round-off; the
  Ansys help page's wording says the opposite (decision 0020, item 2).
- Column pairing.
- The header layout, including a file with no frequency lines.

What they did not settle:
- Which pair is E_theta (only to within a 90 deg rotation or a conjugation).
- The field unit and peak convention, inferred as volts and peak.
- The angle unit.
- Absolute power normalisation.

The owner ruled (2026-11-30):
- Field arrays are named in volts and peak, recorded as inferred.
- A file with no frequency lines is read with an unknown frequency.
- The `frozen` test waits for the adapter or a `lyrebird pattern` extension.

Still needed before the adapter:
1. A dipole export with its HFSS project settings, to fix the column identity,
   the unit and the normalisation.
2. An export of a real installed antenna.
3. The HFSS version and export settings: sphere, frequencies, coordinate
   system, phase centre.
4. The owner's rulings on the five questions above. Decision 0020 lists
   options for each.
5. The `frozen` test, with the adapter.

## ISSUE-012: Heights given to P.528 in the composite: chosen "for now", unvalidated

Raised 2026-11-30, Stage 8. Owner: "go ahead with the fitted surface for now.
Make sure we have it adequately logged to explore again in the future."

The composite (decisions 0017, 0019) maps real terrain onto P.528's smooth
Earth by choosing the two terminal heights P.528 receives and the reference
profile P.526's excess is measured against. No standard covers this, so no
choice is exactly right; each breaks on a different terrain shape.

What was measured (docs/composite-height-study.md, regenerated by
`python tools/composite_height_study.py`): three options over four synthetic
shapes, 720 cases each.

- Mean sea level (decision 0014 as first built): up to 198 dB wrong on a flat
  1 000 m plateau even with the troposcatter rule, because P.528 then thinks
  the path is line of sight and the rule never applies.
- Ground under each antenna: exact on the plateau, but up to 44 dB too
  pessimistic with a ground station on an 80 m knoll.
- Fitted surface (in use): exact on the plateau; within about 4 dB of the
  yardstick for the knoll and the mid-path ridge; up to 15 dB optimistic on
  obstructed valley-to-plateau paths near 200 km (a sloping surface, which
  P.528 cannot represent).

Only the plateau has an exact answer. For the other shapes the comparison is
with a yardstick (free space + absorption + P.526 section 4.5), itself an
approximation not validated for air-ground paths, so the figures are
disagreements, not errors.

Stage 11 (2026-12-03): the comparison tool exists (`links[].measured` and
`lyrebird export comparison`, decision 0023), but there is no measured
air-ground data to use it on yet, so this stays open.

To settle: compare with measured air-ground data over real terrain (Stage 11
measured-data comparison), or with a full-wave or parabolic-equation
reference. The study script takes new options and shapes; rerun it and update
decision 0019 if the choice changes.

## ISSUE-013: Stored path profiles are full size

Raised 2026-12-03, Stage 12 (decision 0024).

`profiles.parquet` holds every point of every profile (sizes are in
`docs/performance.md`). The owner chose this as a simple start. Later: cap the
points per step, always keeping the highest point and the point with the least
clearance, and show that the reduced profile never hides an obstruction.

## ISSUE-014: No envelopes of measured values

Raised 2026-12-03, Stage 12 (decision 0024).

`envelopes.parquet` covers the predicted series only. When a time range has more
steps than the viewer asks for, the API returns an envelope level and no measured
values, because the server computes nothing. If Stage 13's overlay needs them at
every zoom, the core must store measured envelopes as well.

Closed 2026-12-03: `envelopes.parquet` now holds them (decision 0025).

## ISSUE-015: The hosts that serve Cesium ion assets are not confirmed

Raised 2026-12-04, Stage 13 (decision 0025, review log 7).

The online build lists `https://api.cesium.com` only. Published answers disagree on
the host that serves the terrain. To settle it, open the online build with your own
token, read the blocked host in the browser's console, and add it to
`viewer/online/online-hosts.json`.
