# 0012: Antenna pattern files, two-cut reconstruction and polarisation

- Status: proposed (awaiting owner review)
- Date: 2026-11-15
- Stage: 5

## Context

Design doc section 5 fixes the antenna frame, bilinear dB lookup, frequency
tags, provenance, nominal polarisation and a per-antenna cross-polar cap. It
leaves open:

1. which file formats are read, and how each maps its angles onto theta and
   phi (5.1, bullet 4);
2. the "set limit" above which a grid is coarse (5.2);
3. how far a pattern's value at a pole may vary with phi (decision 0009 says
   it must not depend on phi);
4. the two-cut reconstruction method (PLAN.md open question; it blocks
   Stage 5);
5. how two per-antenna cross-polar limits combine into one cap on a link;
6. the sign conventions of the polarisation vectors.

The owner was not available during Stage 5. Each item below is a proposal
that the code implements now, so the stage could proceed. Anything here can
be changed after review without touching the stage's other parts.

## Decision (proposed)

### File formats: link-lyrebird's own CSV layouts first

Two formats are read, both defined by link-lyrebird (`src/link_lyrebird/ingest/patterns.py`
documents them in full):

- `grid-3d`: rows of `theta_deg, phi_deg, gain_dbi` in the antenna-frame
  angles of design doc 5.1, filling a regular grid over the whole sphere;
- `two-cut`: rows of `cut, angle_deg, gain_dbi` for the horizontal cut
  (theta 90, angle = phi) and the vertical cut (x-z plane, angle psi from +z
  toward +x).

Each file opens with required comment lines naming the format and version,
the frequency, the declared band (`<low> to <high>`), the quantity
(directivity, gain or realised gain) and the provenance (datasheet,
measured_isolated or installed). Nothing has a default.

Why not MSI/Planet or NSMA first: their angle conventions (where 0 is, which
way angles turn, how the vertical cut is folded) vary between vendors, and no
specification or sample file is in the repository. Reading them from memory
risks exactly the silent error the design doc warns about. An adapter for
each can follow once a specification and real sample files are supplied;
each will need its own asymmetric-pattern test (5.1, bullet 4).

### Grid rules

- Coarse grid: a step over **5 degrees** in theta or phi raises the flag
  `pattern_coarse_grid`. 5 degrees is the grid on which PLAN.md checks
  interpolation against the closed-form dipole.
- Poles: the values at theta 0 and 180 may differ by at most **0.01 dB**
  across phi; more is an import error.
- Grid values must be finite. A real null (the ideal dipole on its axis,
  -inf dBi) exists only in parametric patterns, which are evaluated from
  their formula and never gridded.
- Parametric patterns get a fourth provenance value, `parametric`.

### Two-cut reconstruction: `lyrebird-two-cut-blend-1` (placeholder for the owner's choice)

With H(phi) the horizontal cut and V_f(theta), V_b(theta) the front
(phi 0) and back (phi 180) halves of the vertical cut, all in dB:

    w(phi)        = cos^2(phi / 2)
    V(theta, phi) = w V_f(theta) + (1 - w) V_b(theta)
    G(theta, phi) = V(theta, phi) + sin^2(theta) [H(phi) - V(90 deg, phi)]

By construction it reproduces both cuts exactly on the principal planes and
gives one value at each pole. Away from those planes it has no physical
basis. The cuts must agree within **0.1 dB** where they meet (theta 90,
phi 0 and 180). The pattern carries the method name and the flag
`pattern_approximation` (design doc 5.3).

This is a simple, fully specified method of link-lyrebird's own, chosen so the
importer and its tests could be built. It was not taken from a publication.
Published reconstruction methods exist (summing and weighted-interpolation
methods from the base-station antenna literature). If the owner prefers one,
it should be implemented from the paper's text and replace this method under
a new name. The tests that check the cuts are reproduced will still apply.

### Polarisation conventions

- Field vectors are complex, with time convention exp(+j omega t). RHCP along
  k is (a - j b)/sqrt 2, where a x b = k (IEEE: clockwise looking along the
  direction of propagation; a test checks this from the definition).
- Each antenna's vector is its *transmit* field toward the other antenna. The
  receiver's is formed along -k, and PLF = |e_tx . rho_rx|^2 with no
  conjugate. This equals the design doc formula with
  e_rx = conj(rho_rx), the wave polarisation the receiver is matched to.
- A linear reference axis along the line of sight has no transverse part.
  The loss is then NaN (undefined, so null in results), not zero.
- **Cap per link = the smaller of the two antennas' cross-polar limits.** The
  less pure antenna sets how deep a null can be. An alternative is to add
  the two cross-polar leakages in linear power, which gives about 17 dB for
  two 20 dB antennas. That is slightly more realistic but harder to explain;
  the owner may prefer it.

### Also in Stage 5

- `lyrebird pattern FILE --theta --phi [--frequency]` prints a pattern's
  metadata and gains. The Stage 5 frozen test uses it, because Stage 5 adds
  a file format. PLAN.md's executable track gains a Stage 5 row.
- ITU-R F.1336 stays in the schema, but loading it is an explicit
  "not implemented" error. Its text is needed (PLAN.md: "when ITU-R F.1336
  is added").
- No new dependencies.

## Owner input (2026-11-15)

The owner's main source of patterns is full 3D far-field files from HFSS
(FFD). That changes the priority of this decision:

- Reading FFD is now the first pattern adapter to add, ahead of MSI and NSMA
  (ISSUE-011). It is not started: it needs a sample FFD file and the
  questions in ISSUE-011 answered.
- FFD carries complex E-theta and E-phi, so it can give the true polarisation
  ellipse in every direction. That bears on the nominal-polarisation and
  cross-polar-cap design (design doc 5.4) and on the dB-only bilinear lookup
  (5.1). Both are convention changes and are proposed in ISSUE-011, not
  decided.
- The two-cut method stays a fallback for datasheet-only antennas. The
  placeholder `lyrebird-two-cut-blend-1` stays until the owner chooses; with
  FFD available the choice matters less.
- The polarisation cap rule (smaller of the two limits) remains proposed.

This decision stays "proposed" until the owner rules on the file formats, the
two-cut method and the cap rule.

## Consequences

- Design doc sections 5.2, 5.3 and 5.4 each gain one appended bullet.
- PLAN.md's open question on two-cut reconstruction points here, still
  marked as awaiting the owner.
