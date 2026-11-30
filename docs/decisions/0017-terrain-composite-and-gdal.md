# 0017: Airborne-over-terrain composite method, P.526 method and GDAL integration

- Status: accepted. The owner chose the three options below on 2026-11-15
  (A, section 4.5, rasterio plus pyogrio). Items marked "to measure" or "to
  confirm" are settled by Stage 8's own tests, not here.
- Date: 2026-11-15
- Stage: 8 (set-up only; no Stage 8 analysis code exists yet)

## Context

Stage 8 adds terrain and buildings. PLAN.md listed one blocking question,
"Confirm the composite airborne-over-terrain method", and three inputs:
the P.526 text, DEM data and a way to read it. The owner supplied
`reference_data/itu/R-REC-P.526-16.pdf` (ITU-R P.526-16, 2025;
SHA-256 in docs/reference-data.md). Everything below that cites an
equation cites that document.

No standard model covers an airborne terminal over specific terrain
(design doc 10.4: P.1812 excludes air-ground paths). v1 therefore builds a
composite and says so in every result that uses it.

## 1. The composite method

### What each part knows

- **P.528-5 (primary).** Smooth-Earth basic transmission loss for a
  stated time percentage, with its own line-of-sight, smooth-Earth
  diffraction and troposcatter modes and atmospheric absorption. It knows
  nothing about hills, and it takes terminal heights above a smooth surface
  (decision 0014 gives it heights above mean sea level).
- **P.526-16 section 4.5 (additive).** A deterministic diffraction loss for
  a real profile: a Bullington equivalent edge (eqs 49 to 57) joined to a
  spherical-Earth diffraction term (section 3.2, eqs 21 to 25) by
  eq. 66. Its profile is in metres above sea level, with the antenna
  heights supplied separately.

### The hazard: counting the Earth's bulge twice

Beyond the smooth-Earth horizon P.528 is already in its diffraction mode, and
P.526 section 4.5 also contains the spherical-Earth term. Adding the whole
P.526 loss to P.528 would count the bulge twice. The design doc's one-line
description ("P.528 plus masking and P.526") did not say how to avoid that.

### Chosen formula (option A)

```
L_total = L_P528 + A_terrain
A_terrain = max( L_526(actual profile) - L_526(reference profile), 0 )      [dB, >= 0]
```

- `L_526(...)` is eq. 66 of P.526-16 section 4.5, evaluated with the same
  terminal altitudes above sea level, the same frequency, and the same
  effective Earth radius.
- The **actual profile** is the DEM (and buildings) along the geodesic, in
  orthometric height, with the terminals' own ground heights at its two ends.
- The **reference profile** is the same path over a smooth Earth: every
  profile height set to 0 m (sea level). This is what P.528 is given, so
  the subtraction removes exactly the part P.528 already contains. The shape
  mirrors P.526's own eq. 66, `L = Lba + max(Lsph - Lbs, 0)`.
- `A_terrain` is never negative: terrain cannot make a link better than the
  smooth-Earth prediction in this method.
- **Masking.** The design doc's rule stands: clearance below 0.6 F1 at the
  worst obstacle (k = 4/3 by default; P.526 eq. 2 gives F1) is reported as
  obstructed. The loss itself is zero for a clear path because eq. 52 and
  eq. 57 give 0 dB when the equivalent edge parameter is at or below
  -0.78 (eq. 31 is valid above -0.78 and J is 0 below it).
- **Where it applies.** The additive model `itu_p526_obstacles` is allowed
  with `itu_p528` only. This settles the provisional item 9 of decision 0014.
  It is never allowed with ITM, which handles terrain itself (design doc 10.3).

### Properties this gives (they become tests)

| Property | Why | Test class |
| --- | --- | --- |
| A DEM that is 0 m everywhere gives `A_terrain = 0` exactly, so the result equals P.528 | The actual and reference profiles are identical | `construct` |
| A path clear of 0.6 F1 everywhere gives `A_terrain = 0` | Eq. 31's -0.78 threshold, eq. 57 with `L_uc = 0` | `construct` |
| `A_terrain >= 0` always | The `max(..., 0)` | `property` |
| Moving a ridge off the path to the side makes `A_terrain` fall to 0 | Clearance returns | `construct` |

### Known limits (recorded in the manifest and the user guide)

1. **A deterministic term on a statistical model.** P.528 is a time-percentage
   prediction; `A_terrain` has no time variability. Adding them shifts every
   percentile by the same amount. No standard validates this combination;
   that is why results carry a composite flag.
2. **Terminal on high ground.** P.528 is given heights above sea level
   (decision 0014). For a ground station on a plateau that over-states its
   height to P.528; `A_terrain` partly corrects it because the reference
   profile is at sea level and the actual profile is not. How well it
   corrects is **to measure**: Stage 8 compares a flat plateau with a
   sea-level flat case at the same heights above ground, states the largest
   difference, and the owner decides whether P.528 should instead be given
   heights above local terrain. This is a candidate change to decision
   0014 item 5; it is not made here.
3. **Small angles.** The knife-edge geometry assumes diffraction angles below
   about 0.2 rad (P.526 section 4.1, symbol list). A high aircraft close to a
   steep obstacle can exceed that. The step is flagged when the angle does.
4. **Thin edges.** Buildings and ridges become edges of the profile; roof
   reflection is not modelled (design doc 7.4; P.526 section 4.3 also says a
   double edge is a good prediction for flat roofs).
5. **No reflection from terrain, and no clutter.** Deferred (PLAN.md).

## 2. The P.526 method

Implement **section 4.5** (general terrestrial path) as the additive model,
with **section 4.1 (single knife edge)** as the independent oracle for hand
calculations.

- Section 4.5 is the method the Recommendation says to use for an
  automatic process on profiles from a database "with no individual
  inspection". That is this tool.
- Section 3.2 (the spherical-Earth part of eq. 66) is fully specified in the
  text (eqs 21 to 25, which call the numerical method of section 3.1.1). Frequencies below
  10 MHz would need the separate LFMF-SmoothEarth program, so they are out of
  the model's envelope.
- Section 4.4 (cascaded cylinders) is not built. It needs a fitted radius per
  obstacle (Attachment 1) and is a later refinement.
- The Fresnel integrals use the Boersma coefficients of eq. 8 for J from
  eq. 30; eq. 31 is the approximation P.526 prints for nu > -0.78.
  Which one the code uses is stated beside the formula, with its difference.
  They differ by 0.01 to 0.1 dB over the range of interest (checked in this
  decision's set-up against SciPy's Fresnel integrals, as a sanity check
  only; SciPy's values are not a test oracle).

### Consequence for the plan's ridge test

Eq. 57 adds `[1 - exp(-L_uc/6)] (10 + 0.02 d)` to the Bullington knife-edge
loss, with `d` in km. For a single ridge, section 4.5 therefore does **not**
return J(nu). The Stage 8 exit criterion "a single synthetic ridge of known
height between two antennas gives the knife-edge loss computed by hand" is
met by a hand calculation that follows eqs 49 to 57. A separate test checks
the section 4.1 value J(nu) (6.02 dB at nu = 0, eq. 30; 6.03 dB from
eq. 31), because that is what the plan's "6.02 dB at grazing" criterion
names. PLAN.md's wording is updated to say so.

### Envelope (to confirm when the plugin is written)

From the text read: section 3.2 applies at 10 MHz and above; section 4 says
its data apply "mainly to VHF and shorter waves (f > 30 MHz)"; section 4.5
needs a maximum profile spacing that is small against the DEM's spacing and
heights above sea level. The plugin sets its lower frequency bound at
30 MHz, finds no upper bound in the sections read (so reports none and
says so), and flags any profile whose spacing exceeds the DEM's native spacing.
Final bounds are cited equation by equation in the plugin.

### The slope k_nu for decision 0011

Decision 0011 required k_nu to come from the text of P.526. From eq. 30,
the slope of J at nu = 0 is 20 / ln 10 = **8.686 dB per unit nu** (checked
numerically: 8.68589). Differentiating eq. 31 gives
`dJ/dnu = (20 / ln 10) / sqrt((nu - 0.1)^2 + 1)`, which is 8.643 dB per unit
nu at nu = 0 and peaks at 8.686 at nu = 0.1. Decision 0011's provisional
"about 9" is consistent. Stage 8 uses 8.686 (the larger of the two, hence the
shorter, safer analysis step) and cites eq. 30.

## 3. GDAL integration

**rasterio for rasters, pyogrio for vectors, both from PyPI binary wheels.**

| | rasterio 1.5.2 | pyogrio 0.13.0 |
| --- | --- | --- |
| Role | GeoTIFF DEMs and imagery | GeoPackage and GeoJSON buildings |
| Licence | BSD-3-Clause | MIT |
| GDAL inside | 3.12.2 | 3.12.4 |
| Size of package and bundled libraries | about 118 MB | about 103 MB |

Reasons:

- PyPI's `gdal` package is source-only and needs a system libgdal. The
  Windows bundle cannot depend on that. Both wheels carry their own GDAL and
  PROJ, so nothing is built or installed separately.
- Design doc section 15 already names "GDAL, rasterio". pyogrio adds vector
  reading with the same licence class.
- A separate vector library is needed because rasterio does not read vector
  formats.

### What was tested in set-up (Linux, Python 3.12)

- rasterio, pyogrio and pyproj (PROJ 9.8.1) import and work in one process.
  A GeoTIFF in EPSG:28353 and a GeoPackage polygon with an attribute
  round-tripped, and a pyproj transform worked afterwards.
- A PyInstaller one-folder build with `--collect-all rasterio --collect-all
  pyogrio` reads and writes both formats, from a folder with spaces and
  non-ASCII characters, with `env -i PATH=/nonexistent` (no environment
  variables and no Python on the path). No hand-written hook was needed
  beyond those two flags. The test script is not in the repository; the real
  frozen check arrives with the first terrain command (below).
- Measured size in the bundle: about 220 MB for the two libraries and their
  data. A trimming pass (unused GDAL drivers, `proj_data` duplicated three
  times) is Stage 14 work, not now.

### Offline rule (hard rule 9)

`link_lyrebird.ingest.gis` is the only way the core opens a GDAL dataset:

- `require_local_path` refuses anything with `://` and any `/vsi...` virtual
  path (`/vsicurl/`, `/vsis3/`, `zip+https://`), because GDAL would open a
  network location from those.
- `offline_env()` wraps every rasterio read in an environment with
  `PROJ_NETWORK=OFF`, applied last so a caller cannot turn it on.
- `gdal_versions()` reports both GDAL builds so a run that reads terrain can
  record them in the manifest (when that arrives in Stage 8).

### Risks, and what covers them

| Risk | Cover |
| --- | --- |
| Three PROJ copies (rasterio, pyogrio, pyproj) look at each other's data | The frozen check runs a CRS transformation in the same process as both libraries, with the environment emptied |
| PROJ data files missing in the bundle | `--collect-all` ships `proj_data` and `gdal_data`; the frozen check reads a projected DEM |
| Result differences between GDAL builds on Windows and Linux | The profile tolerance is stated in the cross-platform comparison (PLAN.md, Platforms) |
| Bundle size | Recorded; trimming is Stage 14 |

### Alternative not taken

rasterio only, with the standard library's `sqlite3` reading GeoPackage and
`json` reading GeoJSON, and a small geometry parser. It saves about 100 MB and
one native stack, at the cost of a GeoPackage parser to write and keep right
(headers, envelopes, empty geometries, multipolygons). Rejected because a
silent parsing error here is a wrong building, which is the failure this
project cares about most. If the bundle size becomes a problem, revisit.

## 4. Set-up done in this change (no analysis code)

- Dependencies `rasterio>=1.4` and `pyogrio>=0.10` added; `uv.lock` updated
  (also adds affine, attrs, click, pyparsing: BSD-3, MIT, BSD-3, MIT); the
  licence guard passes.
- `src/link_lyrebird/ingest/gis.py`: the offline GDAL helper above, with
  tests in `tests/ingest/test_gis.py`.
- `tests/synthetic/terrain.py`: the synthetic DEM generator and building
  writer required by PLAN.md Stage 8 (flat, ridge, plateau, nodata holes;
  geographic and projected grids; GeoPackage footprints), with
  `tests/ingest/test_terrain_fixtures.py` proving each file holds the values
  worked out by hand. A mutation check showed the projected-grid test fails
  when the grid origin is moved one pixel.
- `tools/build_exe.py` collects rasterio and pyogrio.
- Requirement `CONV-7.1-01` registered. The other section 7 and 10
  statements are registered with the tests that verify them, because the
  verification matrix fails on a registered requirement with no passing test.
- PLAN.md Stage 8 marked in progress, with the changes in section 2 above;
  design doc sections 7, 10.4, 15 and 16 updated; the P.526 text added to
  docs/reference-data.md.

## 5. Left for Stage 8 proper

In dependency order: profile extraction along the geodesic (design doc 7.2);
line of sight and Fresnel clearance; the P.526 section 4.1 function and its
tests; section 4.5 (eqs 49 to 66, with section 3.2); buildings merged into
profiles with the replace or add rule; the composite plugin; the terrain
analysis-step limit with k_nu = 8.686 dB per unit nu and the convergence
test; scenario keys for DEMs and buildings (CRS, vertical datum, DSM or DTM,
replace or add); a CLI command that reads a DEM and a GeoPackage, and the
matching `frozen` test (the Stage 8 frozen check in PLAN.md).

## Alternatives considered for the composite

- **B: add the raw P.526 loss to P.528.** Simplest. Rejected: it counts the
  bulge twice beyond the horizon, which overstates loss exactly where the
  link is already weakest.
- **C: mask and flag only, with no added loss.** Honest but gives no number
  behind a ridge, which is the case the user most needs. It remains the
  fallback if option A's validity (limit 2) cannot be shown.
- **P.526 section 4.5 alone, replacing P.528 when obstructed.** Switching
  models gives a step in the time series at the switch. Rejected for a
  replay tool where steps would read as events.
- **ITM or P.452.** ITM is for near-surface terminals (its own limits);
  P.452 is deferred and its scope excludes air-ground paths.
