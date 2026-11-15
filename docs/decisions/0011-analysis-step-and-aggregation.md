# 0011: Analysis step, fast-rate free-space loss and margin aggregation

- Status: accepted (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 6 (with a later part in Stage 8)

## Context

Design doc section 11.2 fixed two rates: fast terms (antenna gains and
polarisation loss, which change as a vehicle rolls) and slow terms (path
profiles and propagation models, which are expensive). It left three things
open:

1. The analysis step: section 11.2 said "default 1 s", section 16 listed the
   default as an open question, and the Stage 1 schema requires the key.
2. Which slow terms really need to be slow.
3. How "the link budget is formed for each" of the minimum, mean and
   maximum. Taking the worst of each fast term separately and then adding
   them gives a margin that may never have occurred.

## Decision

### Free-space loss runs at the fast rate

ITU-R P.525 free-space loss is computed at every fast sample, with the other
fast terms. It is cheap, and it changes quickly at short range: the rate is
dL/dt = (20 / ln 10) ṙ/d = 8.686 ṙ/d dB/s, so at 1 km and 250 m/s a
1 s step would put up to 1.1 dB of error in it.

A slow model (from Stage 7) is evaluated once per analysis step, at the
step's centre T_k. Its contribution to every fast sample in the step is its
excess over free-space loss at T_k:

    L_b(t) = L_fs(t) + [L_model(T_k) - L_fs(T_k)]

The excess and the model's own components are stored per step.

### Worst, mean and best are formed from per-sample sums

At each fast sample i in step k, the fast terms and the step's slow terms are
summed into a received power P_r,i (design doc section 6). Then:

- worst = the minimum of P_r,i over the window, and the margin from it;
- best = the maximum of P_r,i over the window, and the margin from it;
- mean = the mean of P_r,i taken in linear watts, then converted to dBm,
  and the margin from it.

The stored terms in the worst and best rows are the term values at the sample
where the worst or best occurred, so each row's terms add up exactly to its
margin. Each fast term's own minimum and maximum over the window may also be
stored, as diagnostics only.

Example (one window, four samples, everything else constant):

| Sample | Aircraft gain | Polarisation loss | Gain - loss |
| --- | --- | --- | --- |
| 1 | +2.0 dBi | 0.5 dB | +1.5 dB |
| 2 | -3.0 dBi | 0.2 dB | -3.2 dB |
| 3 | +1.0 dBi | 3.0 dB | -2.0 dB |
| 4 | 0.0 dBi | 1.0 dB | -1.0 dB |

Per-sample sums give a worst of -3.2 dB (sample 2), which occurred. Taking
each term's worst separately would give -3.0 - 3.0 = -6.0 dB, which never
occurred.

### The analysis step comes from an error budget

The slow terms are evaluated at the centre of each step. If a slow term
changes at rate dL/dt, the largest error within the step is about
|dL/dt| Δt / 2. Holding that to a tolerance ε gives

    Δt ≤ 2 ε / |dL/dt|,   ε = 0.5 dB (starting value).

The default analysis step is the largest step that meets this for every slow
term, never finer than the fast step. The scenario may set the step
explicitly, which overrides the default. The step used, how it was derived
and its inputs are recorded in the run manifest.

- **Stage 6 (free space only).** With free-space loss at the fast rate there
  are no slow terms, so the error budget sets no bound. The default analysis
  step equals the fast step: nothing is lost to aggregation, and worst, mean
  and best coincide. `analysis_step` becomes optional in the schema.
- **Stage 8 (terrain).** The binding limit becomes terrain diffraction near
  grazing. The natural length is the first Fresnel radius
  F1 = sqrt(λ d1 d2 / d) at the obstacle, and the diffraction parameter is
  ν = sqrt(2) h / F1, where h is the obstacle's height above the direct ray.
  The ray moves past an obstacle at
  ḣ ≈ (x/d)(|v_z| + θ_el |ṙ| + s |v_t|): climb rate, elevation angle times
  range rate, and terrain slope times speed across the path, scaled by the
  obstacle's fractional distance from the fixed end. Then
  Δt ≤ 2 ε F1 / (sqrt(2) k_ν ḣ), with k_ν the slope of the knife-edge loss
  near ν = 0. **k_ν must be taken from the text of ITU-R P.526 when Stage 8
  is built, not from memory.** Rough figures with a provisional
  k_ν ≈ 9 dB per unit ν: 0.1 to 0.5 s for an aircraft over hills at 1 to
  4 GHz, tens of seconds for a ship. Stage 8 also adds a convergence test:
  run a reference flight at Δt and at Δt/4 and check that the slow terms
  agree within ε.
- **Later.** The same criterion can be applied step by step using the actual
  profile, shortening steps only near grazing (the "adaptive refinement" in
  design doc section 11.3).

### Missing samples

Unchanged from decision 0010: a window holding a missing sample has no
aggregate.

## Alternatives considered

- **Reduce each fast term separately, then add.** A deliberately
  conservative bound, but it reports margins that never occurred, and the
  stored terms would not add up to the stored margin.
- **A fixed 1 s default.** Simple, but the analysis above shows the right
  step ranges from under 0.1 s (aircraft near grazing at 4 GHz) to tens of
  seconds (ships), so no fixed value fits all vehicles.
- **All propagation at the slow rate** (the original design doc text). Puts
  avoidable error into the free-space term at short range.

## Consequences

- Design doc section 11.2 items 3 to 6 are amended in place (the registered
  statement texts are unchanged) and gain one appended bullet. Section 16's
  open question on the default analysis step is closed.
- PLAN.md Stage 6 gains these build items. Stage 8 gains the diffraction
  limit and the convergence test.
