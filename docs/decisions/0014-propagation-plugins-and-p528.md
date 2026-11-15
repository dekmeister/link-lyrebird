# 0014: Propagation plugins and ITU-R P.528-5

- Status: accepted. The owner decided items 1 to 3 on 2026-11-15 and
  delegated items 4 to 11 to the implementer the same day (see "Review").
  Item 9 stays provisional until the Stage 8 composite-method question is
  settled.
- Date: 2026-11-15
- Stage: 7

## Context

Stage 7 makes propagation models plugins with enforced validity envelopes
(design doc section 10) and adds ITU-R P.528-5 for air-ground paths from the
NTIA reference implementation. PLAN.md's open question "P.528 binding
approach" blocked the stage. The owner supplied the P.525-5 and P.528-5 texts,
the P.528-5 supplement (data tables and integral software) and NTIA's v5.1
source (docs/reference-data.md).

## Owner decisions (2026-11-15)

1. **Binding: build the C++ and call it through ctypes.** The NTIA source
   is compiled into a shared library by `tools/build_p528.py` (g++ on
   Linux, MSVC on Windows) and called through Python's ctypes. No new
   Python dependency. The library is a git-ignored build product, built in
   development set-up and CI, and bundled into the executable at
   `link_lyrebird/propagation/_native/`. It is located through the new resource
   helper `link_lyrebird.resources` (CLAUDE.md rule 13).
2. **Source: NTIA v5.1, vendored, with one correction.** Comparing NTIA's
   v5.1 tag with the integral software in the ITU supplement showed one
   real defect in v5.1. In `NakagamiRice.cpp`, `[d_p] - 1` should be
   `[d_p - 1]`: a misplaced bracket that reads the wrong column and
   subtracts 1 dB, and changes results at time percentages between the
   points of P.528-5 Tables 4 and 5. The source is vendored in
   `third_party/ntia-p528` (public domain in the US, with redistribution
   allowed worldwide; LICENSE.md), with that line corrected and the change
   noted in `MODIFICATIONS.md`, as NTIA's licence asks. Tests prove the copy
   equals the v5.1 tag apart from that line, and that the corrected function
   equals the ITU integral software. Only `include/`, `src/` and the
   licence and readme files were vendored. `.gitattributes` exempts
   `third_party/` from line-ending normalisation, so the copy stays byte for
   byte. *Owner action:* consider reporting the defect to NTIA.
3. **Required model keys.** A P.528 selection must give
   `polarisation: horizontal | vertical`, which P.528 calls T_pol and which
   sets the ground reflection and diffraction coefficients, and
   `msl_datum`, a datum named in `environment.geoid_grids`. P.528 takes
   heights above mean sea level (design doc 4.3: models that need them
   receive H through the grid). Neither has a default.

## Proposed

4. **Time percentage defaults to 50.** Design doc 6.3 says "A run uses one
   stated percentage per link (median by default)", and decision 0006 allows
   a default where the design doc states one. `time_percent` is therefore
   optional for P.528, and the manifest records whether it came from the
   scenario or the default.
5. **Geometry handed to P.528.** P.528 works on a 6 371 km sphere. link-lyrebird
   gives it the WGS 84 geodesic distance between the antennas' ground points
   (design doc 4.1: ground distance follows the geodesic), and each antenna's
   ellipsoidal height minus the geoid undulation. The low and high terminals
   are sorted by height; the model is reciprocal.
6. **Envelope from the Recommendation, not the code.** P.528-5 Annex 2
   section 1 gives 100 MHz to 30 GHz, heights 1.5 m to 20 000 m, time 1 % to
   99 %, and distance >= 0. Calls outside the envelope are flagged
   `itu_p528_out_of_envelope_<dimension>`. NTIA v5.1 still computes heights
   from 20 km to 80 km, with its own warning: the result is kept and flagged.
   Where the code refuses (below 1.5 m, above 80 km, frequency or
   percentage out of range), the result is NaN with
   `itu_p528_p528_not_computed`. Nothing is clamped. Strict mode
   (`compute_run(..., strict=True)`) raises instead, and the pipeline tests
   use it.
7. **Slow model mechanics (decision 0011).** P.528 is evaluated once per
   analysis step, at the step centre, from positions resampled at T_k. Its
   excess over free space at T_k is added to every fast sample of the step.
   Seven per-step columns and a mode column are added: `model_loss_db`,
   `model_excess_db`, `model_free_space_loss_db`,
   `atmospheric_absorption_db`, `model_distance_m`, `model_tx_height_m`,
   `model_rx_height_m` and `propagation_mode`. They are null for a
   free-space-only link.
8. **A slow model needs an explicit `analysis_step`.** Decision 0011's
   error-budget default for slow terms comes with terrain in Stage 8. Until
   then a scenario using P.528 must state the step, and a run without it is
   refused with that reason.
9. **Planned models validate but do not run.** `itu_p526_obstacles` (design
   doc example, Stage 8) is registered as a planned additive model allowed
   with `itu_p528` only (design doc 10.4: the composite method is P.528 plus
   masking and P.526). The allowed primary is provisional until Stage 8. The
   design doc example therefore validates, and a run refuses it, naming
   Stage 8.
10. **Golden comparison with added columns.** The Stage 6 golden file is
    unchanged. The golden test now compares the golden file's own columns
    exactly, and requires each column added since (the eight above) to be
    listed with its expected value: empty for the free-space example.
11. **P.525 citation.** With the text supplied, free space now cites
    ITU-R P.525-5 (11/2024), Annex section 2.3, equation (5). That closes
    the "version not confirmed" note of decision 0013. P.525-5 states no
    validity limits.

## Review (2026-11-15)

The owner asked for the proposed items to be judged on whether they matter and
are not obvious, and for the rest to be decided without them. Result:

- **Accepted as proposed: 4, 6, 7, 8, 10, 11.** Each follows from a design doc
  statement or a hard rule (4: design doc 6.3; 6: rule 8, no clamping; 7:
  decision 0011; 10 and 11 are bookkeeping). Item 8 is a temporary
  inconvenience that ends when Stage 8 supplies the error-budget default.
- **Accepted, with a known approximation: 5.** P.528 works on a sphere of
  6 371 km, so handing it the WGS 84 geodesic distance and geoid-corrected
  heights is a close approximation, not an exact match. The difference is
  small next to P.528's own uncertainty and is not corrected.
- **Provisional: 9.** Which primary model `itu_p526_obstacles` may be added to
  depends on the composite method for airborne terminals over terrain
  (PLAN.md, Stage 8). The owner decides that at Stage 8.
- **Not reported to NTIA (owner, 2026-11-15):** the `NakagamiRice.cpp`
  bracket defect. The correction stays in the vendored copy and in
  `MODIFICATIONS.md`.

## Verification

- **ITU data tables.** They match horizontal polarisation (T_pol = 0) to
  the printed 0.1 dB and differ from vertical by up to 2.6 dB at 100 MHz, so
  they are horizontal; the text does not say. The table test checks all 50
  tables and all 18 (h1, h2) columns at 20 distances from 0 to 1000 km:
  18 000 values, with a largest difference of 0.0500 dB, within the 0.05 dB
  that 0.1 dB printing allows. It takes about 2.5 minutes on 4 cores.
- **Owner's rule on the table test (2026-11-15).** The full published grid
  (about 900 000 values, roughly 1.5 h on 4 cores) is not run; the run
  started for the gate was stopped. The sampled table test is opt-in
  (`pytest --p528-tables -k itu_tables`). It is run only when the P.528 code
  is edited (`third_party/ntia-p528`, `src/link_lyrebird/propagation/p528.py`,
  `tools/build_p528.py`), and not in normal or gate runs. This replaces
  PLAN.md's "across the full published grid" for Stage 7. Normal runs keep
  the fast P.528 checks: the NTIA examples, the Tables 4 and 5
  interpolation, and the source provenance.
- The four NTIA README examples match within 0.05 dB.
- The corrected interpolation reproduces P.528-5 Tables 4 and 5 at K = -11,
  p = 92.5 and p = 7.5. The uncorrected line would give 2.8508 instead of
  2.9181 at p = 92.5.

## Build notes

- On GCC the header's `__declspec(dllexport)` is defined away
  (`-D__declspec(x)=`), and `<cmath>` is force-included: MSVC's headers
  include it implicitly, and the source relies on that. No source change.
- `-ffp-contract=off` on GCC and `/fp:precise` on MSVC.
- CI builds the library on both platforms; on Windows, Visual Studio is
  found with `vswhere` and `vcvars64.bat`. Untested until CI runs
  (ISSUE-002).
- The vendored C++ is not a Python package, so the licence guard does not
  see it. The Stage 14 notices must include NTIA's LICENSE.md and
  MODIFICATIONS.md.

## Consequences

- Design doc section 10.4 gains one appended bullet; the section 9 example's
  P.528 selection gains `polarisation` and `msl_datum`.
- PLAN.md's open question on the P.528 binding is resolved here.
