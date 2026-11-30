# 0021: ITM and two-ray ground reflection (Stage 9)

- Status: accepted for Stage 9 by the owner's rulings of 2026-11-30 (items
  marked "owner"). The owner then left the session and authorised the merge
  without review. Items marked **review** are choices made during the work
  that the owner has not seen; they are listed again at the end.
- Date: 2026-11-30
- Stage: 9, branch `stage-9`
- Related: decisions 0011 (rates), 0014 (plugins, P.528), 0017 and 0019
  (terrain), design doc 10.4

## Context

PLAN.md Stage 9 adds ITM (Longley-Rice) from the NTIA reference
implementation, in point-to-point mode, and two-ray ground reflection as an
additive model. Before the work started the owner ruled on three questions
(2026-11-30):

1. Vendor NTIA/itm at the **v1.4 tag** (owner).
2. Two-ray is a **fast-rate** term, with **antenna gain looked up toward the
   reflection point**, a **Fresnel reflection coefficient** from the ground
   keys, **flat-Earth** geometry with a curvature flag, combined with
   **P.525 only** (owner).
3. ITM's selection keys get **sensible defaults for everything** (owner).

## Decision: ITM

1. **Source.** NTIA/ITS ITM release v1.4 (`Source code (zip)`, SHA-256
   `db15d877…efe91f1`), vendored **unmodified** in `third_party/ntia-itm`.
   NTIA publishes no public Python wrapper: the wiki's `itm` package installs
   from an internal NTIA share. v1.4's only source change from v1.3 corrects
   the *reported* propagation mode (NTIA/itm issue 2: "All the prediction
   values it returns are correct"). Master is ahead only by `const`, typo and
   driver changes, plus a licence correction (Title 15 → Title 17 USC). That
   corrected licence is added beside the release's (`MODIFICATIONS.md`).
2. **Build.** `tools/build_itm.py`, the same compiler settings as P.528
   (no fused multiply-adds). The sources include `"..\include\itm.h"`. For
   g++ the script writes one-line shim headers named literally
   `..\include\<name>`, so no vendored file is edited. CI builds the library
   on both platforms and the frozen bundle ships it.
3. **Binding.** `ITM_P2P_TLS_Ex` through ctypes; `warnings` is a C `long`
   (`ctypes.c_long`: 32 bits on Windows, 64 on Linux).
4. **Heights: new height reference `above_ground`** (interface change). Each
   antenna's ellipsoidal height minus the profile's height at its end (DEM
   with buildings merged): ITM's structural heights. If an end has no terrain
   the height is NaN and the result is NaN with the `terrain_missing` flag.
   `PropagationModel.height_reference` is now a read-only property in the
   protocol, so the existing models' narrower annotations are unchanged.
5. **Profile.** Raw (ITM handles curvature itself, design doc 7.2), above
   mean sea level of the selection's `msl_datum`, and **equally spaced**:
   PFL has one spacing, so `Terrain.profile(equal_spacing=True)` leaves out
   the grid-crossing points of decision 0019. A model asks for this with an
   `equal_spacing` attribute. The geoid is now attached for every model that
   names an `msl_datum`, not only `msl` models. **review:** a building
   narrower than the DEM spacing can fall between ITM's points.
6. **Envelope** (NTIA README): 20 MHz to 20 GHz, 0.5 m to 3000 m, distance
   above 1 km. Outside the height and frequency limits ITM itself refuses.
   The result is then NaN with `itm_not_computed` and an `itm_error_<name>`
   flag, never clamped. ITM's warning bits become `itm_warning_<name>` flags
   (ERRORS_AND_WARNINGS.md wording in the manifest).
7. **Keys and defaults (owner: defaults for everything).** Required:
   `msl_datum` only, because a geoid grid cannot be defaulted. Every other
   key has a cited default:

   | Key | Default | Source |
   | --- | --- | --- |
   | `time_percent` | 50 | design doc 6.3 (median), as for P.528 |
   | `location_percent`, `situation_percent` | 50 | NTIA wiki ITM Python example ("median") |
   | `climate` | `continental_temperate` | wiki example |
   | `surface_refractivity` (N_0) | 301 | wiki example |
   | `polarisation` | `horizontal` | wiki example |
   | `ground_permittivity`, `ground_conductivity` | 15, 0.005 S/m | wiki ("average ground") and ITU-R P.528-5 Annex 2 section 9 |
   | `variability_mode`, `eliminate_location_variability`, `eliminate_situation_variability` | broadcast, true, false (mdvar 13) | wiki example |

   The wiki page is pinned (commit 1d9fc65) in
   `tests/data/ntia_itm/wiki-ITM-python.qmd`. The manifest records every
   ITM key's value and, under `defaults_used`, each default taken and its
   source. **review:** the wiki values are an NTIA *example*, not a stated
   recommendation (only "average ground" and "median" are labelled). The
   polarisation default in particular is a physical property of the link and
   is worth stating in every scenario. P.526's ground keys stay required
   (decision 0019).
8. **Analysis step.** ITM needs a profile, so a link using it takes the
   terrain default step of decisions 0011 and 0019, whose bound was derived
   for knife-edge diffraction. **review:** whether that bound suits ITM's
   own diffraction.
9. **Combinations.** ITM takes no additive model: P.526 is excluded by
   decision 0017, and two-ray by item 13 below.

## Decision: two-ray

10. **Formula.** A = −20 log10 |1 + ρ R_g e^{j(φ_g + 2π Δr/λ)}|, with
    ρ = (r_0/r_12)(g_r/g_d). Here g_r/g_d is the ratio of the two antennas'
    field gains along the reflected ray to those along the direct ray. The
    loss is signed and can go down to about −6 dB. Δr = 4 h_1 h_2/(r_0 + r_12).
    The geometry is flat Earth (first principles; `propagation/two_ray.py`
    docstring). Heights are the antennas' ellipsoidal heights minus
    (`reflecting_surface_height` + N) at their ground points. The ground
    distance is the WGS 84 geodesic.
11. **Reflection coefficient**: ITU-R P.528-5 Annex 2 section 9, eqs 67 to 77,
    with the scenario's ε_r and σ. **review, important:** eq. (75) for
    vertical polarisation prints α = arctan2(ε sin ψ − Q, ε sin ψ − P). With
    √(ε_r − jX − cos²ψ) = P − jQ, the vertical Fresnel coefficient's
    numerator is (ε s − P) + j(Q − X s). So the phase that belongs with the
    modulus of eq. (74) needs **X sin ψ − Q**; eq. (76) already has the
    matching X sin ψ + Q. With the printed form the phase is wrong by up to
    about 1.7 rad. With the corrected form both polarisations equal the
    complex Fresnel coefficients to 2e-16
    (`tests/propagation/test_two_ray.py`, which also shows the printed form
    failing). link-lyrebird's two-ray uses the corrected form. **The ITU
    integral software and the NTIA P.528 v5.1 code have the printed form**
    (`ReflectionCoefficients.cpp`). That affects P.528's own two-ray region
    for vertical polarisation, which is how the ITU tables were generated.
    link-lyrebird's P.528 model is left as published, because it must
    reproduce the Recommendation and its tables. Whether to report this to
    ITU-R/NTIA is for the owner (compare the NakagamiRice defect, which the
    owner chose not to report).
12. **Antenna gains along the reflected ray.** The reflection point is on
    the ground geodesic at d_1 = d h_1/(h_1 + h_2) from the transmit end, on
    the surface. Each antenna's look angles to it (Stage 3) give its pattern
    gain. The new columns `ground_reflection_loss_at_{min,max}_db`,
    `tx_reflection_gain_at_{min,max}_dbi` and
    `rx_reflection_gain_at_{min,max}_dbi` store the term and those gains for
    the worst and best samples. They are null without two-ray, so the golden
    run is unchanged (listed in its `ADDED_SINCE`).
13. **Fast rate, P.525 only.** Evaluated at every fast sample in
    `pipeline.fast_terms` and added to the free-space loss before the
    per-sample sum, so fast nulls reach the min/mean/max aggregates (decision
    0011). P.528 and ITM already contain the ground-reflected ray, so
    `allowed_primaries = {itu_p525}`. Required keys: `polarisation`,
    `msl_datum`, `ground_permittivity`, `ground_conductivity`,
    `reflecting_surface_height`. No defaults.
14. **Curvature flag.** A sample is flagged `two_ray_flat_earth` when the
    phase of Δr, from flat heights to effective heights
    h_i' = h_i − d_i²/(2 k R1), changes by more than **π/8 rad**, or when an
    effective height is not positive. It is still computed (design doc 10.2).
    **review:** the bound is a proposal. It flags readily: a station 195 m and
    an aircraft 280 m above the surface at 1.35 GHz are flagged already at
    2 km (phase change about 1.7 rad), because the reflected ray's phase is
    very sensitive to curvature. That is accurate rather than a defect, and
    a curved-Earth option (P.528-5 eqs 38 to 59, divergence factor) would be
    the next step.
15. **No result** (NaN, with the reason as a row flag) when an antenna is at
    or below the surface (`two_ray_below_surface`), when either antenna is
    circularly polarised (`two_ray_polarisation_unsupported`; **review**:
    circular sense and polarisation on reflection await decision 0012), or
    where the rays cancel exactly (`two_ray_null`; possible only for ideal
    inputs).

## Consequences

- The requirement registry adds CONV-10.4-03, -05, -10, -11 and -12.
- Frozen checks: an ITM scenario and a two-ray scenario match their unfrozen
  runs byte for byte (`tests/frozen/test_frozen_itm.py`).

## For the owner's review

Items 5 (narrow buildings between ITM points), 7 (the wiki defaults, above
all polarisation), 8 (the terrain step bound for ITM), 11 (the P.528-5
eq. (75) vertical-phase finding, and whether to report it), 14 (the π/8
curvature bound) and 15 (circular polarisation gives no result).
