# 0019: Stage 8 terrain choices: Earth radius, ground constants, buildings, P.528 heights, analysis step

- Status: accepted. Items 1 to 4 are the owner's choices (2026-11-30); item 4
  is accepted "for now" and tracked in ISSUE-012. Items 5 to 8 are
  implementation choices made while building Stage 8, recorded for review.
- Date: 2026-11-30
- Stage: 8
- Amends: decision 0014 item 5 (P.528 heights when the P.526 model is
  used), decision 0017 (reference profile, troposcatter, k_nu for the step
  limit).

All equation numbers cite ITU-R P.526-16 (11/2025),
reference_data/itu/R-REC-P.526-16.pdf (hash checked against
docs/reference-data.md on 2026-11-30).

## 1. Effective Earth radius: k R1 (owner)

Design doc 7.3 said "k times the true radius" without naming the radius.
The true radius is the WGS 84 mean radius R1 = (2a + b) / 3 = 6 371 008.771 m,
derived from the ellipsoid constants already in the code. One constant is
used everywhere: the tool's line-of-sight test, Fresnel clearance, P.526's
C_e and the terrain step limit. With k = 4/3, a_e = 8 494.678 km; the exit
criterion's horizon (100 m antenna, 41.2 km) comes out at 41.22 km.

Rejected: the local radius of curvature along the path (harder to check by
hand, changes with place and direction); P.526's 8 500 km fallback (ignores k).

## 2. Ground constants: required keys (owner)

Section 3.1.1 needs the surface admittance K (eqs 11a, 12a) for beta (eq. 16)
and for the floor G(Y) >= 2 + 20 log10 K. The P.526 selection therefore
requires `polarisation`, `ground_permittivity` (bare number, >= 1) and
`ground_conductivity` (S/m or mS/m, >= 0), with no defaults. K and beta are
computed exactly, so vertical polarisation over sea below 300 MHz is covered.
The units table gains conductivity, internal unit S/m, suffix `_s_per_m`.

## 3. Buildings (owner, with the schema detail added here)

- `buildings.height_attribute` (required) names the feature attribute holding
  each height, in metres.
- `add`: profile height = DEM + building height above ground.
- `replace` with heights above ground: for each run of profile points inside
  footprints, ground = the lower DEM height at the points just before and just
  after the run, so a building already in a DSM is not counted twice.
- Absolute tops replace the DEM (converted to ellipsoidal height); `add` with
  absolute tops is a load error.
- Overlapping footprints: the highest result. The profile's end points are
  never raised (P.526 section 4.5: they "must give terrain height underneath
  the two antennas").
- Point-in-polygon tests run in the file's own CRS (even-odd rule, holes
  respected); WKB is parsed by a small reader (Polygon, MultiPolygon, Z/M).

## 4. Heights given to P.528, and the reference profile (owner, "for now")

Decision 0017 limit 2 required a flat-plateau comparison before deciding.
With heights above mean sea level the composite was up to 324 dB wrong on a
flat plateau (troposcatter) and up to 8 dB within line of sight. The owner
chose:

- **Fitted surface.** When the link has the P.526 model, P.528 is given
  h_ts' = h_ts - h_st and h_rs' = h_rs - h_sr, the heights above the smooth
  surface P.526 fits to the profile (eqs 58 to 64). P.526's reference profile
  is that surface (a straight line from h_st to h_sr) instead of sea level:
  `A_terrain = max(L_526(actual) - L_526(fitted surface), 0)`. A 0 m profile
  gives the original sea-level form, so a 0 m DEM still equals P.528.
- **Troposcatter.** When P.528's mode is troposcatter, A_terrain = 0, because
  diffraction does not limit troposcatter and adding it gave unbounded losses.
  An obstructed step is then flagged `terrain_not_applied_troposcatter`.

The three height options were compared on four shapes (flat plateau, valley
to plateau, knoll under the station, ridge mid-path; 720 cases):
docs/composite-height-study.md, produced by `tools/composite_height_study.py`.
Summary (largest |difference|, dB, clear / obstructed non-troposcatter):

| Shape | Mean sea level | Ground under each | Fitted surface |
| --- | --- | --- | --- |
| Plateau (exact answer) | 3.9 / 197.8 | 0.0 / 0.0 | 0.0 / 0.0 |
| Valley to plateau (yardstick) | 1.8 / 8.3 | 8.7 / 13.9 | 1.9 / 15.2 |
| Knoll under station (yardstick) | 3.3 / 8.6 | 43.6 / 35.6 | 3.3 / 8.6 |
| Ridge mid-path (yardstick) | 3.7 / 8.0 | 3.7 / 8.0 | 3.7 / 4.1 |

Only the plateau has an exact answer. The yardstick (free space + absorption
+ P.526 section 4.5) is an approximation that is not validated for air-ground
paths, so the other rows are disagreements, not errors. The known weak case
of the fitted surface is a sloping surface (valley to plateau at long range),
which P.528 cannot represent. ISSUE-012 keeps the choice open until measured
data (Stage 11) or a full-wave reference can settle it.

Rejected for now: heights above mean sea level (fails on high ground);
heights above the ground under each antenna (one point stands for the path;
fails on a knoll or dip).

## 5. Profile sampling at pixel-centre lines

A profile sampled only at equal spacing missed the bilinear surface's peaks by
up to half a spacing, and the miss changed from step to step as the aircraft
moved: on the convergence test's ridge it put +/-2 dB of jitter into the slow
term, which no analysis step can converge on. The profile therefore also
samples the points where the path crosses a line of pixel centres (where the
bilinear surface has its corners and between which it is linear along the
path). Points are no longer equally spaced; section 4.5 allows that. The
equal spacing still never exceeds the DEM's native spacing (design doc 7.2).

Known residual: a building edge is a step in height, and the first profile
point inside a footprint still moves by up to one spacing between steps.

## 6. The terrain analysis-step limit (implements decision 0011)

    dt <= 2 eps F1 / (sqrt(2) k hdot),  eps = 0.5 dB
    k = k_nu (1 + (10 + 0.02 d) / 6),  k_nu = 20 / ln 10 = 8.686 dB per unit nu
    hdot = (d2 / d) m_tx + (d1 / d) m_rx,  m = |v_up| + theta_el |v_along| + s |v_across|

- **k.** Decision 0017 took k_nu, the slope of J at nu = 0 (eq. 30). The
  composite's loss is L_b of eq. 57, whose slope with L_uc is
  1 + exp(-L_uc/6)(10 + 0.02 d)/6, up to 1 + (10 + 0.02 d)/6 (2.69 for an
  8 km path). With k_nu alone the limit chose 0.7 s where the measured rate
  allowed 0.4 s, and the convergence test failed. The bound above uses the
  largest slope, so it is never too long.
- **Probes.** At the fast times, thinned evenly to at most 5 000 per link,
  wherever the worst obstacle is within 0.6 F1 (below that eq. 52 gives no
  knife-edge loss). Velocities are central differences of the antennas'
  fast-rate positions; s is the DEM's slope at the obstacle, by central
  differences one native spacing away.
- **Result.** The smallest limit over all terrain links, rounded down to whole
  fast steps and never below one. With no probe near grazing the default is the
  fast step. The binding probe is recorded in the manifest
  (`timeline.terrain_step_limit`). A slow model without terrain (P.528 alone)
  still needs `analysis_step`.
- **Check.** The convergence test (a climb out from behind a 150 m ridge)
  chose 0.6 s; at 0.15 s the slow terms agree within 0.31 dB (limit 0.5 dB).

## 7. P.526 model envelope and flags

- Envelope: 30 MHz upward (section 4, "mainly to VHF and shorter waves
  (f > 30 MHz)"; section 3.2 needs 10 MHz and above). The text states no upper
  frequency, height or distance limit, so none is declared.
- Flags: `composite` on every result; `terrain_missing` (no result);
  `obstructed` (below 0.6 F1); `diffraction_angle_large` (above 0.2 rad,
  section 4.1); `terrain_not_applied_troposcatter`.
- J in section 4.5 is eq. 31 for nu > -0.78 and 0 otherwise (eq. 52); the
  section 4.1 function J(nu) uses eq. 30 with the Boersma Fresnel integrals
  (eq. 8, checked against numerical integration of eqs 7a and 7b).

## 8. Results columns

`additive_loss_db` (sum of the additive models, included in
`model_loss_db`), `clearance_m` and `fresnel_radius_m` at the worst obstacle.
The clearance fraction is not a column because the results table requires a
unit suffix on every float column and a fraction has none; it is the ratio of
the two columns, and the `obstructed` flag reports the 0.6 rule.
`model_tx_height_m` and `model_rx_height_m` hold the heights given to P.528.

## Consequences

- Design doc 3.1 (units table), 7.3, 7.4, 9 (example), 10.4 and 11.2 updated.
- PLAN.md Stage 8 exit criteria wording follows items 4 and 6.
- The golden free-space file is unchanged; the three new columns are empty
  for it and listed in its ADDED_SINCE table.
