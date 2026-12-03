# 0023: Exports, platform tracks and comparison with measured data (Stage 11)

- Status: accepted for Stage 11. Items marked "owner" were ruled on by the
  owner on 2026-12-03; items marked **review** are choices made during the
  work that the owner has not ruled on.
- Date: 2026-12-03
- Stage: 11, branch `stage-11`
- Related: decisions 0002, 0010, 0011, 0013, 0020 and 0022; design doc 3.1, 9, 12.3, 13

## Context

Design doc 13 says every export is generated from the run folder, but the
folder held no positions, so no track or replay could be exported from it. It
had no place for recorded signal levels, the core could not draw a plot, and
the usual error statistics average dB values, which design doc 3.1 forbids.

## Decision

1. **Tracks (owner).** `tracks.parquet` joins the run folder: moving
   platforms at the step centres. Fixed platforms, lever arms, mountings and
   the leap-second entries go in the manifest. Runs written before Stage 11
   still read, but cannot make exports that need tracks or UTC.
2. **Dependencies (owner).** matplotlib in the core; pandas and jsonschema for
   tests only. matplotlib needs Pillow, whose licence (MIT-CMU) the guard did
   not recognise. The owner approved a reviewed override on 2026-12-03. The
   13.0.0 wheels for Linux and Windows were read: the GPL text in them is
   FreeType's alternative licence (the FreeType License is chosen, which needs
   a credit in the documentation) and XZ Utils' tools; liblzma is public
   domain or 0BSD. Stage 14 ships the whole licence file.
3. **Measured data in the scenario (owner).** `links[].measured`. The log is
   read, hashed and reduced when the run is computed, and is part of the run
   identifier.
4. **dB statistics (owner).** Bias, RMS error and standard deviation are formed
   over per-step residuals in dB. Nothing else averages dB.
5. **Residual sign (review).** Measured minus predicted: a positive bias means
   the link was better than predicted. The standard deviation divides by n.
6. **What is compared (review).** The step's linear-mean prediction against the
   linear mean of the measured samples in the same window. Measured SNR is
   compared with design doc 6.2's SNR, at the antenna terminals; a modem may
   define its own differently. No calibration offset can be declared.
7. **Outages (review).** Strictly below the threshold (default 0 dB, worst
   margin by default). Edges are window edges; missing steps are `no_data`.
8. **KML (review).** An EGM96 grid is required (OGC KML 2.3, 12-007r2, section
   6.2: altitude is measured from the EGM96 geoid). The tool cannot check that
   the grid given is EGM96; its name and hash are written in the file. Link
   lines are not drawn.
9. **CZML (review).** No margin numbers. Link lines run between antennas.
   Margin bands are below 0 dB, 0 to 10 dB and 10 dB or more, provisional until
   Stage 13. Orientation follows Cesium's model axes: its source says models
   are corrected "such that z is up, and x is forward"
   (`ModelUtility.getAxisCorrectionMatrix`, CesiumGS/cesium, read 2026-12-03).
10. **Link budget page (review).** Every stored column of the step, none left
    out. The PDF rounds to 0.01; the CSV is exact.
11. **UTC past the leap-second table (review).** CSV and GeoPackage cells are
    empty. CZML and KML, which cannot be written without UTC, are refused.
12. **Plots draw every stored step (review)**, not the envelopes of decision
    0022. Values of minus infinity are not drawn and are counted in the footer.

## Consequences

- Stage 12 can serve tracks and measured values from the run folder.
- ISSUE-012 stays open: the comparison exists, but needs real measured data.
- The executable grows by matplotlib and its dependencies.
