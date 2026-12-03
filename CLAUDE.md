# CLAUDE.md

Guidance for Claude Code working in this repository.

## What this project is

An open-source (Apache-2.0) tool that computes time-varying RF link
performance between antennas on moving and fixed platforms from recorded
vehicle logs, and replays the result on a 3D globe. It is an engineering
analysis tool: a wrong number that looks right is the worst possible outcome.

Project name: link-lyrebird (decision 0015). Python package `link_lyrebird`,
command `lyrebird`.

## Read these first

- `docs/conventions-architecture.md`: the design authority. Units, frames,
  datums, sign conventions, data model and architecture.
- `PLAN.md`: the staged build plan, exit criteria and current status.
- `docs/decisions/`: recorded deviations and choices.

Before starting work, read the Status table in `PLAN.md` and work only on the
stage in progress. If the request, the plan and the design doc conflict, stop
and ask. Do not resolve the conflict silently.

## Commands

```
python -m pip install -e ".[dev]"     # set up (CI installs from uv.lock instead)
uv lock                                # after changing dependencies; commit uv.lock
uv lock --check                        # is uv.lock up to date with pyproject.toml
python tools/build_p528.py             # build the NTIA P.528 library (g++ or MSVC); needed to run P.528
python tools/build_itm.py              # build the NTIA ITM library (g++ or MSVC); needed to run ITM
(cd viewer && npm ci)                  # front-end packages (Node.js; install scripts are off)
python tools/build_viewer.py           # build the viewer bundle; needed by lyrebird serve
(cd viewer && npm run types && npm test)  # front-end types and unit tests
python -m playwright install chromium  # the browser of the viewer tests
pytest                                 # full suite, offline guard on
pytest -m "unit or property"           # fast loop
pytest --require-reference             # stage gate: missing reference data fails
pytest --p528-tables -k itu_tables    # P.528 vs a sample of the ITU tables (~3 min); ONLY
                                       # when third_party/ntia-p528, propagation/p528.py or
                                       # tools/build_p528.py is edited. Never the full grid.
ruff check . && ruff format --check .  # lint and format
mypy --strict src                      # types
python tools/licence_guard.py          # dependency licence check; also fails if the installed
                                       # packages differ from uv.lock (decision 0016)
python tools/verification_matrix.py    # rebuild docs/verification-status.md
pytest -m bench --bench -s             # OPTIONAL: 4-hour time and memory budgets (minutes). Not in CI
                                       # or the stage gate; run only when asked or when investigating
                                       # performance (decision 0022)
lyrebird validate <scenario.yaml>      # schema check
lyrebird run <scenario.yaml> [--jobs N]  # compute a run; results do not depend on N
lyrebird export FORMAT <run> --out F    # csv, parquet, gpkg, czml, kml, outages, budget, plot,
                                       # comparison; reads only the run folder (decision 0023)
lyrebird tiles <scenario.yaml> --out D  # display tiles of the DEM and imagery (decision 0024)
lyrebird serve <run> [--tiles D]       # serve a stored run at 127.0.0.1 only
lyrebird view <run> [--tiles D] [--browser]  # serve it and open the viewer; no arguments at all
                                       # give the start page of ./runs
lyrebird position --lat=-30deg --lon=140deg --height=215m --height-datum=AHD --geoid-grid=g.gtx
                                       # convert one position (CRS, datum, lever arm)
lyrebird log-summary <scenario.yaml> <platform>  # read one log as a run would
python tools/build_exe.py              # Windows one-folder bundle (default, offline)
python tools/build_exe.py --online     # opt-in bundle with Cesium online services
pytest -m frozen                       # run tests against the built executable
```

CI runs on Windows and Linux. The Windows executable is built and tested at
every stage gate (see "Windows executable track" in `PLAN.md`).

## Layout

```
src/link_lyrebird/
  units/        unit parsing, dB helpers
  scenario/     schema and loader
  ingest/       log adapters, pattern importers, DEM and building readers
  timeline/     time bases, resampling, aggregation
  geometry/     frames, rotations, look angles, profiles, line of sight
  antenna/      patterns, lookup, polarisation
  propagation/  plugin interface and models
  linkbudget/   term assembly, noise, margin
  results/      run folder, manifest, exports
  cli/          command-line entry points
  tiles/        DEM and imagery to viewer tiles (display only)
  server/       localhost server and run API
viewer/         viewer sources (TypeScript), bundle.mjs and online/
tests/          mirrors src; tests/data holds redistributable fixtures
reference_data/ git-ignored; user-supplied reference material
docs/           design doc, decisions, verification status
tools/          guards, report generators and build scripts
third_party/    vendored third-party source (NTIA P.528, NTIA ITM), kept byte for byte;
                changes listed in each folder's MODIFICATIONS.md
```

Dependencies point one way: core packages never import `server` or `viewer`.

## Hard rules

These come from the design doc. Breaking one is a defect even if tests pass.

1. **The core computes; the viewer displays.** No analysis logic and no
   numeric interpolation of results in the server or the front end.
2. **Units in names.** Internal values are SI float64. Every variable, field
   and column holding a physical quantity ends in its unit suffix
   (`_m`, `_s`, `_hz`, `_rad`, `_w`, `_dbm`, `_dbi`, `_db`, `_k`). Power
   levels are dBm, not dBW (decision 0004). Convert only at boundaries
   (config, exports, UI).
3. **Losses are positive dB; gains are signed.** Sum powers in linear watts.
   Never average dB values.
4. **Frames.** Compute geometry in WGS 84 ECEF. Heights are ellipsoidal
   internally; every height input declares its vertical datum. Never compute
   distances in a projected CRS.
5. **Attitude.** Unit quaternions, Hamilton convention, order (x, y, z, w),
   rotating body to local NED. Euler angles only at boundaries
   (yaw, pitch, roll; 3-2-1). Never interpolate Euler angles; use SLERP.
6. **Time.** Continuous seconds from the scenario epoch. Adapters declare
   their time base. No extrapolation; gaps become nulls.
7. **Missing is null.** Never substitute zero, a sentinel or a default for
   missing data, missing terrain or a failed computation. One exception, for
   display tiles only: missing terrain is drawn on the bare ellipsoid and marked
   by the coverage tiles (decision 0024).
8. **Validity envelopes.** Every propagation model declares its envelope and
   every out-of-envelope result is flagged. Never clamp inputs to fit.
9. **Offline by default.** The core never makes a network call. No CDN
   links and no telemetry anywhere. Cesium's online services exist only in
   the opt-in viewer build (`LYREBIRD_ONLINE_SERVICES`, default off): they are
   compiled out of the default bundle, never enabled by a run-time setting
   in that bundle, and never given a shipped token. Do not add any other
   online feature, and do not change the default of the option.
10. **Licences.** No GPL or AGPL dependency in the core. Do not copy code
    from GPL projects. Do not commit third-party data (DEMs, imagery, geoid
    grids, ITU files). Check the licence of anything new before adding it.
11. **Raw inputs are read-only.** Never modify a user's log or data file.
12. **Reproducibility.** Same inputs and version give byte-identical results.
    No wall-clock time, random seeds or unordered iteration in result paths.
13. **Windows is the delivery target.** Everything must work on Windows and
    from the frozen executable. Use `pathlib`, never hard-coded separators or
    POSIX-only calls; locate bundled data files through one resource helper,
    never relative to the working directory; assume paths may contain spaces
    and non-ASCII characters and that the install location is read-only.

## UI rules

For all front-end work. The spec is `docs/ui/UI-SPEC.md`; decision 0025 lists where
this project differs from it, and wins. `docs/ui/reference/` and the fixture are
design references, not product code.

- **The core computes, the UI presents.** If a number is missing, add it to the core
  and the API. Never derive it in the UI, not even for drawing.
- **Formatting goes through the formatting module only.** No `toFixed` in components.
  dB, dBm and dBi to 1 dp, minus sign U+2212, `-0.0` shown as `0.0`, `null` shown as
  `—` with a reason. Power is dBm; heights are ellipsoidal, with the datum stated.
- **Units on every value.** Tabular figures (`.num`) on every number.
- **Tokens only.** No raw hex colours outside `tokens.css`. Globe overlays use
  `--globe-*` in both themes, with a dark casing under every line.
- **Margin state = colour + glyph + pattern**, always all three.
- **Flags show on the globe, the timeline and the table** with the same ID, never red
  and never a fill. Wording is neutral.
- **Plots draw the stored envelopes.** Never average or thin margin or received power.
  A gap is a broken line.
- **Keyboard handlers are scoped to the app root** and ignored while a text field has
  focus. Real buttons and inputs, a visible focus ring, axe-core clean.
- **No decoration**: no gradients, shadows, illustrations or emoji.

## Testing rules

- Write the tests for an exit criterion before or with the code, not after.
- **Never derive an expected value from the code under test.** Expected
  values come from a closed-form derivation, a published source or a
  reference implementation, and the test says which.
- **Never invent or recall reference values.** If a number should come from a
  standard, a paper or a dataset and the source is not in the repository or
  `reference_data/`, write the test, mark it `needs_reference`, and tell the
  user what to supply. Do not fill the gap with a plausible number.
- Show the derivation for hand-calculated values in a comment: formula,
  inputs, result.
- State a tolerance and its reason in every numeric comparison. Do not
  loosen a tolerance to make a test pass; find out why it fails.
- Sign and convention tests must be able to fail: include cases where a
  flipped sign, a swapped axis or a swapped argument order changes the answer.
- Do not delete, skip or weaken a failing test without the user's agreement.
- When a stage adds a native library, a data file or a new file format, add
  the matching `frozen` test so the executable is proven to bundle it.
- Mark each test with its class (`unit`, `property`, `reference`,
  `construct`, `golden`, `e2e`, `bench`, `frozen`) and, where it verifies a design doc
  statement, with `@pytest.mark.req("<id>")`.
- Golden files change only by an explicit, explained update, never as a side
  effect of making the suite pass.

## Implementing standards

- Implement from the text of the Recommendation or wrap the reference
  implementation. Cite the document number, version and equation number in
  the code beside each formula.
- If the standard's text is not available to you, say so and ask for it.
  Do not reconstruct a model from memory.
- Record the standard and implementation version in the plugin metadata so
  it reaches the run manifest.
- Keep the standard's symbol names in a comment where local names differ.

## Workflow

1. Confirm the stage in progress in `PLAN.md`. Work on one stage per branch.
2. Assign identifiers to the design doc statements the stage covers.
3. Write tests for the exit criteria, then the implementation.
4. Run the fast loop often; run the full gate before declaring the stage done.
5. At the gate: update the Status table, regenerate the verification matrix,
   and summarise for the user what passed, what is blocked and what was
   decided.
6. Record any design deviation in `docs/decisions/NNNN-title.md` and update
   the design doc in the same change. Propose; do not decide alone on
   anything that changes a convention.

## Git

These rules override the global "never commit" preference for this repository.

- **Branches.** `main` is the only long-lived branch. Each stage gets a
  `stage-N` branch cut from an up-to-date `main`. Only one stage branch is
  open at a time; the exception is the viewer (Stage 13), which may be
  pulled forward after Stage 6. Fixes to earlier stages go on a small
  `fix/<topic>` branch off `main` (`docs/<topic>` for documentation and
  decision changes); afterwards, rebase the open stage branch
  onto `main` (or merge `main` into it if the branch has been shared).
- **Commits.** Claude commits on the stage or fix branch whenever it is
  satisfied with a coherent step: lint, types and the fast loop pass, and the
  message says what changed and why. Do not commit failing or half-done work.
- **Merges.** Claude merges a stage branch into `main` with a merge commit
  (`git merge --no-ff`, never squash) once it is satisfied the stage gate in
  `PLAN.md` has passed, then deletes the branch. A fix branch merges once its
  tests pass. Never start stage N+1 before stage N is merged.
- **Pushes.** Only the user pushes, or Claude when the user explicitly says
  to push. Never push on Claude's own initiative, and never force-push.
- **CI.** Until the GitHub repository exists, the CI exit criteria cannot
  run. The owner accepted merging with them deferred (decision 0003); once
  the remote exists, the first CI run must pass on Windows and Linux before
  any further merge.

## Code style

- Python 3.12, full type hints, `mypy --strict` clean.
- Small pure functions for the maths; no hidden state; vectorise with NumPy.
- Dataclasses or typed models for records; no bare dicts across module
  boundaries.
- Errors are explicit exception types with messages that name the file, key
  or time step involved.
- Docstrings state units, frames and sign conventions of every argument and
  return value.
- Australian English in documentation and user-facing text (polarisation,
  metre, licence as a noun).

## When to stop and ask

- A convention is ambiguous or missing in the design doc.
- A reference source or dataset is needed and not present.
- A test can only pass by loosening a tolerance or changing an expected value.
- A new dependency, a native build step or a licence question comes up.
- Something works unfrozen but fails in the executable, and the fix would
  change how data files or native libraries are located.
- Anything would make the default build able to reach the network.
- Work would cross into a later stage.
- An item in "Open questions that block specific stages" in `PLAN.md` is reached.
