# 0020: HFSS far-field (.ffd) reader: format sources and parsing choices

- Status: accepted (owner, 2026-11-30). Items marked "owner" were ruled
  directly; the owner accepted the rest, including the strict-validation
  choices in item 7, after review. The ISSUE-011 options listed below remain
  undecided.
- Date: 2026-11-30
- Stage: 5 follow-up (ISSUE-011), branch `stage-5-ffd`
- Related: decision 0012 (pattern formats, still proposed), ISSUE-011

## Context

The owner's main pattern source is HFSS far-field files (ISSUE-011). This
step adds only a reader that turns an `.ffd` file into a typed, validated
record (`src/link_lyrebird/ingest/hfss_ffd.py`, `read_ffd` returning
`FfdFile`). Gain conversion, frame mapping, interpolation, polarisation,
scenario and CLI integration, and the XML, JSON and `eep.txt` companion files
are out of scope. They wait for the owner's rulings and a known-answer
export.

No written specification of the file covers everything. The sources and how
far each reaches:

| Source | What it supports |
| --- | --- |
| Ansys HFSS 2024 R2 help, "Export Element Pattern" (<https://ansyshelp.ansys.com/public/Views/Secured/Electronics/v242/en/Subsystems/HFSS/Content/ReportsandPostProc/ExportElementPattern.htm>), read 2026-11-30 | "the first two lines are the theta, phi angle definitions (i.e. start, end angle and # of angles)"; an example header `0 180 91`, `-180 180 181`, `Frequencies 1`, `Frequency 5.000000000000000e+09`; "Each data line contains the eTheta and ePhi in complex #"; AzOverEl and ElOverAz files open with a line naming the variant. It does not state the column order, real/imaginary layout, field unit, peak or RMS convention, angle unit or frequency unit. |
| PyAEDT reader, `__init_ffd` in `src/ansys/aedt/core/visualization/advanced/farfield_visualization.py`, ansys/pyaedt commit 506de9bd1144937b0287073b432d6377ed2119ba (MIT) | Column order: `complex(col0, col1)` is rETheta, `complex(col2, col3)` is rEPhi. Axes are `linspace(start, stop, count)` in degrees (`deg2rad` elsewhere in the file). `combine_farfield` reshapes to (n_theta, n_phi) and computes gain as `2*pi*|rE|^2 / (P*377)`. This is Ansys's implementation, not a specification. Only its behaviour is followed; no code is reused. |
| Four PyAEDT sample files (docs/reference-data.md) | Header layout and row counts; loop order and column pairing via two physical identities (below). |

## Decision

1. **Layout read.** Line 1 is theta `start stop count`, line 2 is phi. Then
   either `Frequencies N` followed by N blocks, each `Frequency <Hz>` and
   M x N rows, or (no frequency lines) one block of M x N rows. Each row has
   four numbers: Re E_theta, Im E_theta, Re E_phi, Im E_phi (PyAEDT).
2. **Loop order: phi fastest, then theta, then frequency.** The help page
   says "The second angle is always the outer loop, same as for theta phi".
   Read literally, with phi on the second line, that makes theta vary
   fastest. The data contradicts it:
   - In the three T46 samples, with phi fastest, the field along theta = 0 is
     one vector rotated by phi, with a relative spread of about 1e-15.
     E(-theta, phi) = -E(theta, phi + 180 deg) holds to about 3e-15.
   - With theta fastest, both fail at order one.
   - PyAEDT's reshape agrees.

   The page wording is recorded here as a conflict, not followed. The
   derivation of both identities is in `tests/ingest/test_hfss_ffd_reference.py`.
3. **Field arrays named `r_e_theta_v`, `r_e_phi_v` (owner):** r E in volts,
   peak phasors. This is *inferred*, not documented:
   - PyAEDT's gain formula is 2 pi |rE|^2 / (377 P), the radiation intensity
     of peak phasors divided by P / (4 pi).
   - A local integration of |rE|^2 / (2 eta) over the sphere for one element
     of two sample sets came out 0.04 to 0.22 dB above the recorded radiated
     power, cause unknown. An RMS convention would show as about 3 dB.

   ISSUE-011's dipole export is needed to confirm it. These samples are not
   good enough to set a gain tolerance.
4. **Angles in degrees, frequency in hertz.** This follows the help page's
   example values and PyAEDT, though neither unit is stated on the page.
   Internally the record holds radians and hertz.
5. **Angles kept as stored.** Negative theta is not folded and the
   duplicated phi endpoint (-180 and 180) is not dropped. That belongs to the
   frame mapping, which is an owner ruling in ISSUE-011.
6. **No frequency lines (owner):** the file is accepted with
   `frequency_hz = None`. The frequency is unknown and no value is invented.
   The adapter must make the user supply it or refuse the file.
7. **Strict validation.** Each of the following is a `PatternError` naming
   the file and, where one is at fault, the line:
   - a malformed header;
   - a wrong token count;
   - a non-numeric or non-finite value;
   - a short or long block;
   - a frequency count mismatch;
   - a duplicate frequency;
   - a non-positive frequency;
   - an unsupported variant.

   Nothing is padded, truncated or defaulted. Specific choices:
   - Numbers must match a plain decimal or exponent form. `nan`, `inf`, `1_0`
     and hex are rejected, even though Python's `float()` accepts some of
     them.
   - A count is a decimal integer of at least 1. Headers in scientific
     notation are accepted for start and stop (T04 writes them so).
   - A count of 1 needs start = stop. A count above 1 needs start < stop. A
     descending range has no sample, so it is rejected.
   - `AzOverEl` and `ElOverAz` files have no sample, so they are rejected
     with an error naming the variant.
   - A blank line inside the data is an error. Trailing blank lines are
     allowed.
   - CRLF line ends and a UTF-8 byte-order mark are accepted, since Windows
     exports are expected.
   - PyAEDT's weaknesses are avoided: it parses header values with `int()`
     (which rejects T04's header) and splits the whole text on the word
     "Frequency".
8. **Frozen test deferred (owner).** CLAUDE.md asks for a `frozen` test when
   a stage adds a file format. With no CLI path, the reader can't be run from
   the executable. The test is added with the adapter, or with an extension
   of `lyrebird pattern`, whichever comes first. The reader is pure Python
   using NumPy, already bundled, and adds no data file or native library.
9. **Not wired in.** `read_ffd` is not exported from `link_lyrebird.ingest`
   and `load_pattern` does not call it.

## Verified and not verified

Verified:
- **Loop order and column pairing**, by the pole identity and the
  negative-theta identity on real exports.
- **Header parsing** of all four samples, including T04's scientific-notation
  header with no frequency lines.

Not verified:
- **Which column pair is E_theta.** The identities can't tell
  (E_theta, E_phi) from (-E_phi, E_theta), a 90 deg rotation of the
  transverse field, or detect a conjugation of both components. This rests on
  PyAEDT alone until a dipole export (field purely E_theta for a z-directed
  dipole) is supplied.
- **The field unit and peak convention** (item 3).
- **The angle and frequency units** (item 4).
- **The help page's loop-order sentence** (item 2): either it is wrong, or
  "second angle" means something other than the second header line.

## Options for the owner's ISSUE-011 rulings (not decided here)

- **Pattern kind.**
  - (a) A new `field-3d` kind beside the dB grids, used for polarisation
    instead of the nominal polarisation and cross-polar cap.
  - (b) Convert to a dB `grid-3d` plus a nominal polarisation, discarding
    phase. That is simplest, but it loses the polarisation ellipse.
- **Interpolation.**
  - (a) Bilinear on |E|^2 in dB, plus a separately interpolated polarisation
    state from unit-normalised components.
  - (b) Bilinear on the complex components after removing a reference phase
    per cell.
  - (c) No interpolation: nearest sample, with a coarse-grid flag.
- **Frame mapping.**
  - (a) Assume the HFSS global axes are the antenna frame. Fold negative
    theta with the identity in item 2 and check that the folded halves agree.
  - (b) Add a scenario key for a rotation from the HFSS coordinate system to
    the antenna frame, with the asymmetric-pattern test of design doc 5.1.
- **Pole tolerance.** The samples are exact at the poles to round-off, but
  FEM exports of other set-ups may not be. Tune against the owner's export,
  not a guess.
- **Several frequencies.**
  - (a) One pattern per block, each with its frequency tag and a band the
    user declares.
  - (b) Choose the nearest block to the link frequency and flag it.
  - (c) Interpolate between blocks: not recommended without a source.

## Consequences

- New module `src/link_lyrebird/ingest/hfss_ffd.py`. Tests in
  `tests/ingest/test_hfss_ffd.py` (synthetic, committed fixtures in
  `tests/data/hfss/`) and `tests/ingest/test_hfss_ffd_reference.py`
  (reference, PyAEDT samples).
- `docs/reference-data.md` lists the four samples.
- ISSUE-011 is updated and stays open.
- Design doc 5.3 "Pattern sources" bullet gains: "An HFSS `.ffd` reader
  exists (decision 0020); it is not yet a pattern source." PLAN.md's Stage 5
  row notes the reader (both accepted by the owner, 2026-11-30).
