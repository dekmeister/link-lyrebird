# PLAN.md

Staged build plan for the RF link modelling tool. Project name: link-lyrebird
(Python package `link_lyrebird`, command `lyrebird`; decision 0015).

The design authority is `docs/conventions-architecture.md` (the "design doc").
This plan says in what order to build it and how each stage is proven. If the
plan and the design doc disagree, stop and raise it; do not pick one silently.

## Status

Update this table at the end of every stage. One stage is in progress at a time.

| Stage | Title | Status |
| --- | --- | --- |
| 0 | Repository, tooling and guard rails | Merged; CI passed on Windows and Linux (2026-11-15, [0018](docs/decisions/0018-first-ci-run.md)); the CI criteria deferred by [0003](docs/decisions/0003-merge-before-ci.md) are now met |
| 1 | Units, quantities and scenario schema | Merged; CI passed on Windows and Linux (2026-11-15, [0018](docs/decisions/0018-first-ci-run.md)). Local Linux gate passes, including the frozen check |
| 2 | Geodesy and frames | Merged; CI passed on Windows and Linux (2026-11-15, [0018](docs/decisions/0018-first-ci-run.md)). Local Linux gate passes with reference data, including the frozen check |
| 3 | Attitude, lever arms and look angles | Merged; CI passed on Windows and Linux (2026-11-15, [0018](docs/decisions/0018-first-ci-run.md)). Local Linux gate passes, including a frozen check for SciPy |
| 4 | Log ingestion and timeline | Merged; CI passed on Windows and Linux (2026-11-15, [0018](docs/decisions/0018-first-ci-run.md)). Local Linux gate passes, including a frozen check for CSV logs. Fast-step default and required gap limit settled in decision 0010's review; scenario keys arrive in Stage 6 |
| 5 | Antenna patterns and polarisation | Merged; CI passed on Windows and Linux (2026-11-15, [0018](docs/decisions/0018-first-ci-run.md)). Local Linux gate passes, including a frozen check for pattern files. Formats, two-cut method and polarisation conventions proposed in [0012](docs/decisions/0012-antenna-patterns-and-polarisation.md), awaiting owner review; HFSS FFD adapter wanted next (ISSUE-011); its `.ffd` reader is merged ([0020](docs/decisions/0020-hfss-ffd-reader.md)), the adapter waits for a dipole export and owner rulings |
| 6 | Headless vertical slice: free-space link budget, run folder, CLI | Merged; CI passed on Windows and Linux (2026-11-15, [0018](docs/decisions/0018-first-ci-run.md)). Local Linux gate passes, including the frozen byte-for-byte run check (pyarrow bundled). Run-folder and link-budget details accepted in [0013](docs/decisions/0013-run-folder-and-link-budget.md) |
| 7 | Propagation plugin framework and P.528 | Merged; CI passed on Windows and Linux (2026-11-15, [0018](docs/decisions/0018-first-ci-run.md)). Local Linux gate passes, including the frozen P.528 run. ITU table check is a 20-distance sample, run only when P.528 code changes (owner's rule). See [0014](docs/decisions/0014-propagation-plugins-and-p528.md) |
| 8 | Terrain, line of sight, diffraction and buildings | Merged; CI passed on Windows and Linux (2026-11-30, run 46395786405), including the terrain frozen checks. Local Linux gate passes with reference data; verification matrix 121/121. Choices in [0017](docs/decisions/0017-terrain-composite-and-gdal.md) and [0019](docs/decisions/0019-stage-8-terrain-choices.md); P.528 heights open to review (ISSUE-012) |
| 9 | Additional models: ITM and two-ray | Merged; CI passed on Windows and Linux (2026-11-30, run 46403322522), including the ITM and two-ray frozen checks. Local Linux gate passes with reference data; verification matrix 126/126. Choices in [0021](docs/decisions/0021-itm-and-two-ray.md), several open to owner review (ITM defaults, curvature bound, P.528-5 eq. 75 vertical phase) |
| 10 | Scale and performance | Merged; CI passed on Windows and Linux (2026-12-03, run 47094202220), including the benchmarks and the frozen parallel run. Local Linux gate passes with reference data, including the frozen parallel run and the 4-hour benchmarks; verification matrix 131/131. Choices in [0022](docs/decisions/0022-scale-and-performance.md) (items 3 to 8 open to owner review), measurements in [performance.md](docs/performance.md) |
| 11 | Exports and measured-data comparison | Merged; CI passed on Windows and Linux (2026-12-03, run 47099809361), including the frozen export test. Local Linux gate passes with reference data, including the frozen export test; verification matrix 145/145. Choices in [0023](docs/decisions/0023-exports-and-measured-data.md) (items 5 to 12 open to owner review). ISSUE-012 stays open: there is no measured air-ground data yet |
| 12 | Local server and tile pipeline | Merged; CI passed on Windows and Linux (2026-12-03, run 47104162639). Local Linux gate passes with reference data, including the executable server and tile tests; verification matrix 154/154. Choices in [0024](docs/decisions/0024-server-and-tiles.md) (items 4 to 9 open to owner review; the hosts that serve Cesium ion assets are still to be confirmed) |
| 13 | Viewer | Local Linux gate passes with reference data, including the viewer from the executable; verification matrix 176/176. CI passed on Windows and Linux (run 47196786548), including both frozen executables and the embedded window on Windows. Manual checks, screenshot baselines and the Cesium ion hosts (ISSUE-015) are open to the owner. Choices and review log in [0025](docs/decisions/0025-viewer.md); sub-steps U0 to U8 in [UI-PLAN.md](docs/ui/UI-PLAN.md), as changed by 0025 |
| 14 | Packaging, documentation and release | Not started |

## How the stages were chosen

1. **Dependency order.** Each stage uses only what earlier stages proved.
   Geometry comes before antennas, antennas before link budgets, and the
   viewer last, because the viewer only displays stored results.
2. **Every stage has an independent oracle.** A stage is only a stage if its
   output can be checked against something that is not the code under test:
   a closed-form result, a published test set, a reference implementation's
   vectors, or a scenario whose answer is known by construction.
3. **Headless first.** Stages 0 to 11 need no browser. A complete, exportable
   analysis exists at the end of Stage 6 and is correct for free space.
4. **Risk early where it is cheap.** Frames, datums and rotations cause the
   most silent errors, so they are Stages 2 and 3 and are tested hardest.
5. **Hard-to-automate work last.** The viewer is the least automatable part,
   so by the time it starts, every number it shows is already verified.

6. **Packaging is tested from the start.** The Windows executable is the
   delivery target, and native libraries (GDAL, PROJ, propagation DLLs) are
   the main packaging risk. An executable is built and exercised in CI from
   Stage 0, and each stage adds a check that its new capability works when
   frozen (see "Windows executable track").

The viewer can be pulled forward to follow Stage 6 if visual feedback is
wanted sooner. Nothing in Stages 7 to 11 depends on it, and it depends on
nothing in them except the exports in Stage 11 (CZML).

## Stage gate rules

A stage is complete only when all of the following hold:

- Every exit criterion listed for the stage passes in CI.
- The full test suite from all earlier stages still passes.
- `ruff`, `mypy --strict` and the offline guard pass.
- `bench` criteria are optional and do not hold up a gate (owner, 2026-12-03).
- Coverage of the packages touched by the stage is at least 90 % of lines.
  Coverage is a floor, not a goal; the reference tests are what matter.
- The Status table and `docs/verification-status.md` are updated.
- Any deviation from the design doc is recorded in `docs/decisions/` and the
  design doc is updated in the same change.

Do not start the next stage's code before the gate passes. Work one stage per
branch.

## Test strategy

### Test classes

| Marker | Meaning | Oracle |
| --- | --- | --- |
| `unit` | One function or class | Hand-derived expected values |
| `property` | Invariants over generated inputs (Hypothesis) | Mathematical identities |
| `reference` | Comparison against external data or implementations | Published test sets and vectors |
| `construct` | Synthetic scenario with an answer known by construction | Closed-form geometry or physics |
| `golden` | Stored run re-computed and compared | Previously reviewed output |
| `e2e` | CLI or browser driven end to end | Combination of the above |
| `bench` | Timing and memory budgets. Optional: run by hand with `--bench`, never in CI or the stage gate (owner, 2026-12-03; decision 0022) | Stated budgets |
| `frozen` | Runs the built Windows executable as a subprocess | Same expected values as the unfrozen tests |

### Rules for expected values

- An expected value is never produced by running the code under test and
  pasting the output. Golden files are the single exception, and each golden
  file is created only after its contents are explained by `construct` or
  `reference` tests.
- Every hand-derived expected value has its derivation in a comment or a
  linked note, with the formula and the inputs.
- Every `reference` test names its source: document, version, table or file.
- Every comparison states a tolerance and the reason for it.
- Reference values are never invented or recalled from memory. If a source is
  not available in the repository or `reference_data/`, the test is written,
  marked `needs_reference`, and reported as a blocker for the stage gate.

### Reference data

- `tests/data/` holds small files that may be redistributed (synthetic logs,
  generated DEMs, NTIA test vectors if their terms allow).
- `reference_data/` is git-ignored and holds material the user supplies:
  ITU validation files, geoid grids, GeographicLib test sets.
  `docs/reference-data.md` lists each file, where to obtain it and its hash.
- Reference tests skip with a clear message when a file is absent. The stage
  gate runs with `--require-reference`, which turns those skips into failures.

### Traceability

- Each normative statement in the design doc gets an identifier when its
  stage starts, for example `CONV-4.3-02` (section 4.3, second statement).
- Tests declare what they verify with `@pytest.mark.req("CONV-4.3-02")`.
- `tools/verification_matrix.py` builds `docs/verification-status.md` from
  the markers and the latest test results. A requirement with no passing
  test is listed as unverified.

### Platforms

- CI runs the full suite on Windows and Linux. Windows is the delivery
  target; Linux is supported for development.
- Tests use `pathlib`, temporary directories with spaces in the path, and no
  POSIX-only behaviour. A test that passes on one platform only is a failure.
- Byte-identical results are required on the same platform and build.
  Between Windows and Linux, maths libraries may differ in the last bits, so
  golden comparisons across platforms use a stated numeric tolerance
  (starting figure 1e-9 dB) and report the largest difference seen.

### Windows executable track

The executable is a one-folder bundle containing `lyrebird.exe`. It is built
on the Windows CI runner at every stage gate and exercised by `frozen`
tests, which run the built executable as a subprocess with the network
blocked. Each stage adds the check for what it introduced:

| Stage | Frozen check added |
| --- | --- |
| 0 | `lyrebird.exe --version` runs from a path containing spaces, on a runner with no Python on PATH |
| 1 | `lyrebird.exe validate` accepts the example scenario and rejects a broken one |
| 2 | A datum transformation and a geoid conversion succeed (proves PROJ data files are bundled) |
| 3 | `lyrebird.exe position` with an attitude and lever arm matches the unfrozen result (proves SciPy is bundled; added because SciPy is a native library) |
| 4 | `lyrebird.exe log-summary` reads a synthetic CSV log and matches the unfrozen result (added because Stage 4 adds a file format) |
| 5 | `lyrebird.exe pattern` reads a grid-3d and a two-cut pattern file and matches the unfrozen lookup (added because Stage 5 adds a file format) |
| 6 | `lyrebird.exe run` matches the unfrozen run on the same machine byte for byte |
| 7 | A P.528 scenario runs (proves the native propagation library loads) |
| 8 | A terrain scenario reads a GeoTIFF DEM and a GeoPackage (proves GDAL drivers and data are bundled) |
| 9 | An ITM scenario runs |
| 10 | `lyrebird.exe run --jobs 2` matches a one-process unfrozen run byte for byte (added because worker processes restart the executable) |
| 11 | Every export format is written and re-read |
| 12 | The server starts from the executable, binds to loopback and serves a run; `lyrebird.exe tiles` matches the library byte for byte (proves GDAL's PNG driver is bundled) |
| 13 | The executable opens the viewer; the Playwright suite passes against the frozen server |
| 14 | Release bundle checks (see Stage 14) |

A frozen check that fails blocks the stage gate like any other test.

### Online services build option

Cesium's online terrain, imagery and geocoder are excluded from the default
build and exist only in an opt-in build. The rules, verified in Stages 12
and 13:

- One build option (`LYREBIRD_ONLINE_SERVICES`, default off) selects the
  online viewer bundle. Nothing at run time can turn the default build online.
- The default bundle contains no online endpoint strings and no token.
- The online build stays offline until the user supplies their own Cesium
  ion token in local settings. No token is ever committed or shipped.
- The option changes the viewer only. The core and all results are identical.
- Artefact names state which build they are.

### Synthetic fixtures (built once, reused by every stage)

- **Synthetic log generator** (Stage 4): produces trajectories from analytic
  motion (straight line, circular orbit, coordinated turn, fixed site) at any
  rate and in any supported time base, with exact truth available.
- **Synthetic DEM generator** (Stage 8): writes small GeoTIFFs for flat
  ground, a single ridge, a plateau and nodata holes, in a chosen CRS and
  vertical datum.
- **Synthetic patterns** (Stage 5): isotropic, analytic dipole, and one
  deliberately asymmetric pattern with a single lobe at a known direction.

---

## Stage 0: Repository, tooling and guard rails

**Goal.** A repository where the rules of this plan are enforced by machines.

**Build**
- `pyproject.toml`, `src/link_lyrebird/` layout, Python 3.12, Apache-2.0 `LICENSE`.
- `ruff`, `mypy --strict`, `pytest`, `hypothesis`, `pytest-cov`.
- Offline guard: tests run with sockets blocked except loopback.
- Licence guard: a script that lists dependency licences and fails on
  GPL or AGPL in the core dependency set.
- Custom pytest markers, `--require-reference`, and the `req` marker.
- `tools/verification_matrix.py` (can emit an empty matrix).
- CI workflow running lint, types, tests, coverage and both guards, on
  Windows and Linux.
- Freezing tool selected and recorded in `docs/decisions/` (licence must
  permit distributing the bundle under Apache-2.0). Build script producing
  the one-folder Windows bundle; `frozen` test marker and harness.
- `docs/conventions-architecture.md` exported from the design doc.

**Exit criteria (automated)**
- CI passes on a clean clone on both platforms.
- `frozen`: the Stage 0 check in the Windows executable track passes.
- A test that opens a non-loopback socket fails.
- Adding a GPL-licensed package to the core dependencies fails the licence guard.
- `lyrebird --version` prints the version.

## Stage 1: Units, quantities and scenario schema

**Goal.** Nothing enters the core without a unit; scenario files are validated.

**Build**
- Unit parsing at the boundary (`"1.35 GHz"` to hertz as float64).
- dB helpers: dBm (internal power level), dBW at the boundaries, linear
  conversion, linear-domain summation.
- Scenario schema and loader (YAML), schema version, relative path resolution.
- Error types for load failures.

**Exit criteria (automated)**
- `unit`: every unit in design doc section 3 parses to the correct SI value.
- `unit`: a bare number where a unit is required is a load error.
- `unit`: an unknown key anywhere in a scenario is a load error.
- `unit`: summing two equal powers gives +10 log10(2) = +3.0102999566 dB
  (tolerance 1e-9 dB; "3.0103 dB" rounded).
- `property`: dB to linear to dB round-trips within 1e-12 relative.
- `unit`: the example scenario in the design doc loads; ten deliberately
  broken variants each fail with the expected error.

## Stage 2: Geodesy and frames

**Goal.** Positions, distances and directions on the WGS 84 ellipsoid are right.

**Build**
- Geodetic to ECEF and back; ECEF to local NED rotation.
- Geodesic distance, azimuths and intermediate points (through PROJ).
- CRS transformation at ingestion (EPSG code in, WGS 84 out).
- Vertical datum conversion with a geoid grid; datum declaration is mandatory.
- Straight-line range, azimuth and elevation between two points.

**Exit criteria (automated)**
- `property`: geodetic to ECEF to geodetic round-trips within 1e-8 m for
  heights from -1 km to 100 km, including the poles and the antimeridian
  (1e-9 m is below float64 resolution at the Earth's radius; decision 0008).
- `reference`: geodesic distance and azimuths match a subset of the
  GeographicLib test set within 1e-6 m and 1e-9 degrees (state the subset).
- `unit`: NED rotation matrices are orthonormal with determinant +1.
- `construct`: a point directly above another has elevation +90 degrees and
  range equal to the height difference.
- `construct`: a point due north at the same ellipsoidal height has azimuth 0
  and a negative elevation that matches the closed-form Earth-curvature drop.
- `unit`: a height with no declared datum is a load error.
- `reference`: orthometric to ellipsoidal conversion matches published geoid
  undulation values at a set of test points (source and tolerance stated).
- `unit`: a GDA94 input is transformed, not passed through.

## Stage 3: Attitude, lever arms and look angles

**Goal.** Given a platform's position and attitude, the antenna's position and
the direction to another antenna in the antenna frame are right.

**Build**
- Quaternion type (Hamilton, x y z w, body to NED) on top of SciPy.
- Euler (yaw, pitch, roll; 3-2-1) conversion at the boundaries only.
- Lever arm to ECEF; mounting rotation; look vector to (theta, phi).

**Exit criteria (automated)**
- `property`: rotation composition, inverse and norm preservation hold.
- `unit`: Euler to quaternion matches hand-worked aerospace cases
  (pure yaw 90, pure pitch 30, pure roll 45, and one combined case).
- `construct`: level aircraft heading north, antenna 1 m forward: antenna is
  1 m north of the reference point in ECEF terms (tolerance 1e-6 m).
- `construct`: aircraft rolled 90 degrees right, antenna 1 m out the right
  wing: antenna is 1 m below the reference point.
- `construct`: a belly antenna (mounting roll 180) on a level aircraft sees a
  ground station directly below along its +z axis (theta 0).
- `construct`: the same aircraft banked 30 degrees shifts theta by 30 degrees
  in the expected direction. Sign errors must fail this test.
- `property`: look-angle results are unchanged when the whole scenario is
  moved to a different latitude and longitude (frame independence).

## Stage 4: Log ingestion and timeline

**Goal.** Raw logs become trajectories on a common timeline without silent
alteration.

**Build**
- Adapter interface and a generic CSV adapter with a column mapping.
- Time bases: UTC, GPS time, boot-relative with offset.
- Resampling: linear position in ECEF, SLERP attitude, gap limit, no
  extrapolation.
- Fast timeline, analysis timeline, and min / linear-mean / max aggregation.
- Raw file hashing.
- The synthetic log generator fixture.

**Exit criteria (automated)**
- `construct`: a synthetic circular-orbit log sampled at 100 Hz and resampled
  to 10 Hz matches analytic truth within a stated bound derived from the
  chord error of linear interpolation.
- `construct`: SLERP between two attitudes at the midpoint equals the
  analytic half-rotation.
- `unit`: the same log declared as GPS time and as UTC differs by exactly the
  leap-second offset on the internal timeline.
- `unit`: a gap longer than the limit yields nulls for every affected step,
  and no step outside the log's time span has a value.
- `unit`: aggregation of a known sinusoidal gain series returns the exact
  minimum, maximum and linear mean.
- `construct`: a roll oscillation faster than the analysis step is still
  visible in the min and max aggregates (the aliasing test).
- `unit`: the raw file is byte-identical after ingestion and its hash is recorded.

## Stage 5: Antenna patterns and polarisation

**Goal.** Gain toward the other antenna and polarisation mismatch are right.

**Build**
- Pattern grid type, bilinear dB lookup, frequency tag, provenance field.
- Parametric patterns: isotropic and ideal half-wave dipole first.
- CSV 3D grid importer; one two-cut importer with the reconstruction method
  chosen in the open questions.
- Nominal polarisation (linear, RHCP, LHCP), mismatch loss, cross-polar cap.

**Exit criteria (automated)**
- `unit`: half-wave dipole peak gain is 2.15 dBi broadside and the pattern
  matches the closed-form expression at 1 degree steps within 0.01 dB.
- `construct`: a dipole sampled to a 5 degree grid then looked up at
  off-grid angles is within a stated interpolation bound of the formula.
- `construct`: the asymmetric pattern's lobe appears at the expected
  (theta, phi) after import through each supported format.
- `unit`: polarisation loss is 0 dB co-polar, capped at the cross-polar limit
  when orthogonal, 3.01 dB at 45 degrees linear, 3.01 dB circular to linear,
  and capped for RHCP to LHCP.
- `construct`: two vertical dipoles on level platforms have 0 dB mismatch;
  rotating one platform by 60 degrees about the line of sight gives 6.02 dB
  (cos squared of 60).
- `unit`: lookup outside the pattern's declared band raises the warning flag.
- `reference` (when ITU-R F.1336 is added): matches the Recommendation's
  formula at tabulated points.

## Stage 6: Headless vertical slice

**Goal.** A scenario file in, a verified run folder and CSV out, for free space.

**Build**
- ITU-R P.525 free-space loss as the first propagation model (simple
  internal interface; the plugin framework arrives in Stage 7).
- Link budget assembly, noise model, SNR and margin, per-term storage.
- Run folder: Parquet results, JSON manifest with hashes and versions.
- CLI: `lyrebird validate`, `lyrebird run`, `lyrebird export csv`.
- Timeline keys (decisions 0010, 0011): a required gap limit; an optional
  fast step defaulting to the slowest log's median interval; an optional
  analysis step defaulting to the fast step (no slow terms yet).
- Free-space loss at the fast rate; worst, mean and best formed from
  per-sample sums, with each row's terms taken from the sample where the
  worst or best occurred (decision 0011).
- Leap-second scenario keys (decision 0010, owner-review amendment 1): a
  newer IERS `leap-seconds.list`, used when it expires later than the
  built-in table, and an opt-in assumption of no new leap seconds after the
  expiry, recorded in the manifest and flagged on the results that depend
  on it.

**Exit criteria (automated)**
- `unit`: free-space loss at 1000 MHz and 100 km is 132.45 dB (0.01 dB).
- `unit`: thermal noise for 290 K and 1 MHz is -113.98 dBm (0.01 dB).
  Derivation: k T B = 1.380649e-23 J/K x 290 K x 1e6 Hz = 4.0039e-15 W;
  10 log10(4.0039e-15 W / 1e-3 W) = -113.975 dBm (that is, -143.975 dBW).
- `unit`: three complete hand-worked link budgets, each with the derivation
  stored beside the test, match to 0.01 dB in every term.
- `construct`: an aircraft on a circular orbit around a ground station, both
  isotropic, gives constant received power equal to the hand calculation.
- `construct`: the same orbit with a dipole on a banked aircraft reproduces
  the analytic gain variation.
- `e2e`: `lyrebird run` on the example scenario (the free-space variant in
  `examples/free-space`, decision 0013) produces a run folder whose
  schema, units-in-names and null handling match design doc section 13.
- `e2e`: running twice gives byte-identical result files; changing one input
  byte changes the manifest hash.
- `construct`: two antennas whose lowest gains fall on different fast
  samples give a worst margin equal to the lowest per-sample sum, not the
  sum of the separate minima; the worst row's terms add up to its margin.
- `unit`: the linear-mean margin of a window equals the hand-computed mean
  of the per-sample received powers in watts.
- `construct`: a log with a one-minute dropout longer than the gap limit
  gives null steps for the dropout and valid steps on both sides.
- `unit`: a scenario without a gap limit fails validation; one without an
  analysis step uses the fast step, and the manifest records both.
- `golden`: the first golden run is recorded, after the tests above pass.

## Stage 7: Propagation plugin framework and P.528

**Goal.** Models are plugins with enforced validity envelopes; air-ground loss
comes from the reference implementation.

**Build**
- `PropagationModel` protocol, `Envelope`, `ModelResult`, flags.
- Envelope checking, strict mode, primary and additive composition rules.
- P.525 moved onto the plugin interface.
- ITU-R P.528-5 from the NTIA reference implementation, pinned to a release.
  First check whether NTIA publishes a maintained Python wrapper for that
  release; otherwise build the C++ source and bind it. Record the choice in
  `docs/decisions/`.

**Exit criteria (automated)**
- `unit`: a call outside each envelope dimension sets the flag naming that
  dimension; in strict mode it raises.
- `unit`: a disallowed primary and additive combination is a load error.
- `reference`: P.528 matches the ITU validation data files for the
  Recommendation, at a 20-distance sample of every table and column
  (18 000 values; tolerance stated and justified from the data's printed
  precision). The owner replaced the full published grid with this sample,
  which is run only when the P.528 code is edited (decision 0014).
- `reference`: P.528 matches the example values in the NTIA repository.
- `golden`: the Stage 6 golden run is unchanged after the refactor.
- `e2e`: a scenario using P.528 records the standard, implementation version
  and time percentage in the manifest.

## Stage 8: Terrain, line of sight, diffraction and buildings

**Goal.** Terrain and buildings affect links correctly and never silently.

**Build**
- DEM reader (GDAL), CRS and vertical datum handling, DSM or DTM declaration.
- Path profile extraction along the geodesic.
- Line-of-sight test with k-factor; Fresnel clearance.
- ITU-R P.526-16 diffraction: single knife edge (section 4.1, the oracle for
  hand calculations) and the general-path method of section 4.5 with
  section 3.2, as chosen in decision 0017.
- Buildings as extruded footprints merged into profiles (replace or add rule).
- Composite method: P.528 plus the terrain excess over a sea-level smooth
  Earth from P.526 section 4.5, flagged as composite (decision 0017).
- The synthetic DEM generator fixture.
- The terrain limit on the default analysis step (decision 0011), with k_nu
  taken from the text of P.526.

**Exit criteria (automated)**
- `construct`: on a flat synthetic DEM, profile heights equal the constant
  height at every sample, in both height references.
- `construct`: radio horizon over smooth ground with k = 4/3 and a 100 m
  antenna is 41.2 km (0.1 km); line of sight flips at that distance.
- `unit`: first Fresnel radius matches the formula at three hand cases.
- `unit`: knife-edge loss at grazing incidence (nu = 0) is 6.02 dB (0.05 dB);
  further values match the Recommendation's formula or tabulated curve.
- `construct`: a single synthetic ridge of known height between two antennas
  gives the loss computed by hand for that geometry, following P.526
  section 4.5 eqs 49 to 57 (which add a term to the knife-edge loss, so the
  value is not J(nu); decision 0017). The section 4.1 value J(nu) is tested
  separately.
- `construct`: a DEM that is 0 m everywhere gives a composite result equal to
  P.528, and a path clear of 0.6 of the first Fresnel radius adds 0 dB.
- `property`: the terrain excess is never negative.
- `construct`: a flat plateau compared with a sea-level flat case at the same
  heights above ground; the largest difference is stated (decision 0017,
  limit 2). Stated, and settled by decision 0019: with P.528 given heights
  above the fitted surface the two agree exactly; the comparison of the
  options is docs/composite-height-study.md (ISSUE-012 keeps it open).
- `construct`: no terrain excess is added while P.528 is in troposcatter
  mode, and an obstructed step is flagged (decision 0019).
- `construct`: a building placed on a clear path produces the same loss as a
  ridge of identical height and position.
- `unit`: a profile crossing nodata or leaving coverage is an error for that
  step, not zero height.
- `unit`: with a DSM and the replace rule, building height is not counted twice.
- `unit`: a model that handles curvature itself receives the raw profile
  (asserted by a spy model plugin).
- `reference`: the same DEM read in two different CRSs gives profiles that
  agree within the resampling tolerance.
- `construct`: a reference flight over a synthetic ridge run at the default
  analysis step and at a quarter of it gives slow terms that agree within
  0.5 dB (decision 0011).

## Stage 9: Additional models: ITM and two-ray

**Goal.** Terrain paths between near-surface terminals and flat-surface
multipath are covered.

**Build**
- ITM (Longley-Rice) from the NTIA reference implementation, point-to-point mode
  (NTIA v1.4, unmodified; decision 0021).
- Two-ray ground reflection as an additive model: fast rate, with P.525 only,
  antenna gains toward the reflection point, flat Earth with a curvature flag
  (decision 0021).

**Exit criteria (automated)**
- `reference`: ITM matches the NTIA repository's test vectors.
- `unit`: ITM envelope flags fire for terminal heights and frequencies outside
  the documented limits (limits taken from the model documentation, cited).
- `construct`: two-ray loss matches the closed-form expression over a perfect
  reflector, including null positions, at three geometries.
- `construct`: at long range and low heights two-ray tends to the
  fourth-power distance law within a stated bound.

## Stage 10: Scale and performance

**Goal.** Hours of high-rate logs run in acceptable time with identical answers.

**Build**
- Parallel execution across links and time chunks.
- DEM tile cache and profile cache (exact end points; decision 0022).
- Min and max envelope pyramids for plotting (`envelopes.parquet` in the run
  folder; decision 0022).
- Benchmarks and a profiling report.

**Exit criteria (automated)**
- `e2e`: serial and parallel runs of the same scenario are byte-identical.
- `bench` (optional): a 4-hour synthetic log at 100 Hz, two links, free space, completes
  within a budget set from the first measurement and then held as a
  regression limit (record the machine).
- `bench` (optional): the same log with a terrain model at a 1 s analysis step completes
  within its own recorded budget.
- `bench` (optional): peak memory stays under a stated limit for the 4-hour case.
- `unit`: envelope pyramids contain the true minimum and maximum of every bin.
- `golden`: all golden runs unchanged.

## Stage 11: Exports and measured-data comparison

**Goal.** Results leave the tool in standard formats and can be compared with
recorded signal levels.

**Build**
- Exports: Parquet, CSV, GeoPackage track, CZML, KML, outage intervals,
  link budget at a selected time, plots.
- Measured-value ingestion (RSSI or SNR columns) and comparison statistics.
- `tracks.parquet` and `measured.parquet` in the run folder (decision 0023).

**Exit criteria (automated)**
- `e2e`: each export is re-read with an independent library (GDAL for
  GeoPackage, a CZML or JSON schema check, pandas for CSV) and its values
  equal the run folder's values exactly.
- `unit`: outage intervals for a synthetic margin series with known
  crossings match the expected start, end and duration.
- `construct`: a synthetic "measured" series equal to prediction plus a
  known offset and noise yields the known bias and RMS error.
- `unit`: every export carries the run identifier.

## Stage 12: Local server and tile pipeline

**Goal.** A stored run and its map data can be served to a browser, locally only.

**Build**
- Server bound to 127.0.0.1: run metadata, time-series slices, link budget at
  time t, path profile at time t, CZML, static viewer bundle, tiles.
- `lyrebird tiles`: DEM to terrain tiles and GeoTIFF to image tiles (tool and
  format per the open question; licence checked).
- The `LYREBIRD_ONLINE_SERVICES` build option plumbed through the viewer build
  and the bundle build, with distinct artefact names. Content security
  policy headers per build: loopback only by default; loopback plus the
  listed Cesium hosts in the online build.

**Exit criteria (automated)**
- `unit`: the default build's response headers carry a content security
  policy that permits loopback only.
- `unit`: with the build option unset, empty or set to any value other than
  the documented one, the default bundle is produced.
- `unit`: the server refuses to bind to a non-loopback address.
- `e2e`: every API response equals the corresponding run folder values
  exactly (no server-side interpolation).
- `unit`: a request for a time between analysis steps returns the nearest
  step and states which step it returned.
- `e2e`: tiles generated from a synthetic DEM and image form a complete
  pyramid; a sampled tile decodes to the expected height or colour.
- `bench` (optional): a time-series request over a 4-hour run returns within a stated
  budget using the envelope pyramid.

## Stage 13: Viewer

**Goal.** Replay of a run on a 3D globe, with panels, showing only stored values.

The visual direction is the owner's handover in `docs/ui/` (Direction C). Its steps U0
to U8 are sub-steps of this stage, as changed by decision 0025.

**Build**
- CesiumJS vendored, local terrain and imagery. Online services compiled out
  of the default bundle and present only in the opt-in bundle.
- Online bundle: token entry in local settings, persistent "online map
  data" indicator whenever online terrain or imagery is active.
- Windows launch: embedded window through the system WebView2 runtime, with
  a `--browser` option to use the default browser instead.
- Globe entities from CZML; link lines coloured by margin; flag markers.
- Timeline with play, pause, step, speed and scrub; margin plot with
  threshold, outages and measured overlay.
- Link budget panel, path profile panel, scenario tree, antenna view.

**Exit criteria (automated, Playwright with software WebGL)**
- `e2e`: loading a run makes no request to any host other than loopback.
- `unit`: the default bundle's files contain no Cesium ion or other online
  endpoint strings and no token (static scan of the built output).
- `e2e`: the default bundle ignores an ion token placed in settings, in the
  config file or in a URL parameter.
- `e2e` (online bundle, network mocked): with no token, no external request
  is made; with a token, requests go only to the allow-listed hosts and the
  online indicator is shown.
- `e2e`: link budget values are identical in the default and online bundles.
- `frozen`: the executable opens the viewer with `--browser`; the embedded
  window path is covered where the CI runner has WebView2.
- `e2e`: for ten sampled times, every number in the link budget panel equals
  the API value for that step, formatted to the stated precision.
- `e2e`: scrubbing backward and forward to the same time shows identical values.
- `e2e`: a flagged step shows its flag on the timeline, the table and the globe.
- `e2e`: the margin colour scale passes a contrast and non-colour-cue check
  against the design tokens.
- `unit` (front end): formatting, unit display and nearest-step logic.
- `e2e`: screenshot comparison of each panel against reviewed baselines.

**Manual checks (cannot be automated; record the result)**
- Visual review on a target machine: motion is smooth and terrain aligns
  with imagery and tracks.
- A WebGL smoke test on the most restricted target machine.
- The embedded window on a target machine, including one without WebView2.
- Whether security tooling on a target machine blocks or quarantines the
  unsigned executable.

## Stage 14: Packaging, documentation and release

**Goal.** Someone else can install it offline, trust it and extend it.

**Build**
- Windows release: one-folder bundle with `lyrebird.exe`, zipped, in default
  and (separately named) online variants, with checksums.
- Offline Python install bundle (wheels plus viewer bundle) for Linux and
  for development use.
- Third-party licence notices included in every bundle.
- User guide, scenario reference, adapter and model plugin guides.
- Published verification status and licence inventory.

**Exit criteria (automated)**
- `frozen`: on a clean Windows runner with no Python and the network
  disabled, unzip the default release, run the example scenario end to end
  and open the viewer; results match the golden run.
- `frozen`: the release runs from a read-only location and from a path with
  spaces and non-ASCII characters, without administrator rights.
- `unit`: the default release archive passes the static scan for online
  endpoints; the online release is named as such.
- `unit`: every bundled component appears in the licence notices.
- `e2e`: install from the offline wheel bundle in a clean environment with
  the network disabled, then run the example scenario end to end.
- `e2e`: every code example in the documentation runs.
- The verification matrix shows no unverified requirement for released features.
- The licence inventory matches the dependency lock file.

---

## Deferred (not in this plan)

- HF: ITU-R P.533 skywave and P.368 groundwave.
- Reflections, urban multipath and ray tracing.
- Interference analysis (C/I, aggregate emitters).
- ITU-R P.452, P.2108 clutter, P.676 gases, P.372 external noise tables.
- Time-percentage sweeps for availability statistics.
- Scenario editing in the 3D view.
- Planning mode with synthetic trajectories and coverage maps.
- Satellite nodes.

## Open questions that block specific stages

| Question | Blocks |
| --- | --- |
| First real log formats and what they report | Stage 4 (beyond the generic CSV adapter) |
| ~~Fast-timeline rate and default gap limit~~ Resolved: fast step defaults to the slowest log's interval, gap limit required ([0010](docs/decisions/0010-timeline-and-log-ingestion.md)); analysis step from an error budget ([0011](docs/decisions/0011-analysis-step-and-aggregation.md)) | Stage 6 |
| ~~Internal power reference: dBW or dBm~~ Resolved: dBm ([0004](docs/decisions/0004-power-reference-dbm.md)) | Stage 1 |
| Two-cut pattern reconstruction method. Placeholder `lyrebird-two-cut-blend-1` implemented so Stage 5 could proceed; owner to confirm or choose a published method ([0012](docs/decisions/0012-antenna-patterns-and-polarisation.md)) | Stage 5 (importer exists; method replaceable) |
| ~~P.528 binding approach~~ Resolved: NTIA v5.1 vendored with one correction, built and called through ctypes ([0014](docs/decisions/0014-propagation-plugins-and-p528.md)) | Stage 7 |
| ~~Confirm the composite airborne-over-terrain method~~ Resolved: option A, P.528 plus the P.526 section 4.5 terrain excess ([0017](docs/decisions/0017-terrain-composite-and-gdal.md)); P.528 gets heights above the profile's fitted surface and no excess is added in troposcatter ([0019](docs/decisions/0019-stage-8-terrain-choices.md)), open to review (ISSUE-012) | Stage 8 |
| ~~Terrain tile format and tool~~ Resolved: quantized-mesh-1.0 written by the tool itself ([0024](docs/decisions/0024-server-and-tiles.md)) | Stage 12 |
| ~~Visual direction~~ Resolved: Direction C, `docs/ui/` ([0025](docs/decisions/0025-viewer.md)) | Stage 13 |
| ~~Freezing tool for the Windows executable~~ Resolved: PyInstaller ([0001](docs/decisions/0001-freezing-tool.md)) | Stage 0 |
| WebView2 present on target machines, or browser fallback only | Stage 13 |
| Windows versions, GPU constraints | Stages 13 and 14 |
| Code signing or application allowlisting requirements | Stage 14 |
