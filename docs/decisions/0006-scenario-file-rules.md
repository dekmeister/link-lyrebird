# 0006: Scenario file rules: YAML subset, quantities, paths, timestamps, defaults

- Status: accepted (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 1

## Context

Design doc section 9 fixes YAML, unit strings, unknown-key rejection and
paths relative to the scenario file. It leaves open how strictly YAML is
read, which unit spellings are accepted, how paths and timestamps are
written and when a default may apply. Each of these can silently change a
number, so Stage 1 has to fix them.

## Decision

1. **Strict YAML subset.** Plain scalars resolve as in the YAML 1.2 core
   schema, restricted to null, booleans, decimal integers and decimal floats;
   everything else is text for the schema to judge. This stops YAML 1.1
   surprises: `NO` as false, `12:30` as 750, `010` as 8, timestamps as
   `datetime`. Duplicate keys, non-text keys, explicit tags other than the
   core ones, recursive aliases and multiple documents are errors. Merge keys
   (`<<`) are not supported. (`link_lyrebird/scenario/yaml_strict.py`)
2. **Quantity strings.** `<number> <unit>`, with the space optional. Unit
   symbols are case-sensitive, so `mW` and `MW`, or `MHz` and `mHz`, are never
   confused. Accepted symbols: length `m km ft NM`; duration `s ms min h`;
   frequency `Hz kHz MHz GHz`; angle `deg degree rad`; power level
   `dBm dBW W mW` (stored as dBm); gain `dBi`; loss or ratio `dB`;
   temperature `K`. `ft` is the international foot (0.3048 m) and `NM` the
   international nautical mile (1852 m). Scale factors are applied in exact
   decimal arithmetic and rounded to float64 once. `nan`, `inf` and
   hexadecimal are not numbers.
3. **Bare numbers.** Allowed only for dimensionless values (`k_factor`) and
   for values whose key names their unit (`time_percent`). Everywhere else a
   bare number is a load error, as the design doc requires.
4. **Losses and gains.** Loss fields (`feeder_loss`, `noise_figure`) must be
   zero or positive. Gains and ratios such as `required_snr` are signed.
5. **Paths.** `/` is the separator on every platform; a backslash is an error
   rather than a guess, so a scenario folder moves between Windows and Linux
   unchanged. Relative paths resolve against the scenario file's folder;
   absolute paths are kept. An absolute path starts with `/` or a Windows
   drive (`D:/data/dem.tif`); a drive without a root (`D:data/dem.tif`) is an
   error. (Clarified 2026-11-15 after the first Windows CI run, which showed
   that a drive path was being joined onto the scenario folder.)
6. **Timestamps.** ISO 8601 with date and time to the second, up to six
   fractional digits, ending in `Z` or `+00:00`. No zone, or another offset,
   is an error: local time is never assumed.
7. **Defaults.** A missing key is an error unless the design doc states a
   default. The two defaults are `k_factor` 4/3 (section 7) and
   `cross_polar_limit` 20 dB (section 5). The `environment` block may be left
   out entirely (no DEM, buildings or imagery; k-factor at its default).
8. **Schema-level consistency** is checked at load time: unique identifiers,
   links that name existing antennas, a transmitter with `tx_power`, and a
   receiver with exactly one margin mode (noise figure, bandwidth and
   required SNR, or a sensitivity; design doc section 6).

The design doc gains one bullet at the end of section 3.1 (item 3) and four
at the end of section 9.1 (items 5 to 7), so existing requirement
identifiers keep their numbers.

## Open points for the owner

- Stage 1 accepts `antenna_temperature` and `feeder_temperature` on a radio
  but requires neither. Stage 6 must decide whether the noise model needs
  them (no default exists in the design doc).
- Parametric patterns accept `isotropic`, `half_wave_dipole` and
  `itu_f1336_omni` (with `peak_gain` only). The F.1336 parameter list is
  provisional until Stage 5 implements it from the Recommendation's text;
  sector and dish patterns are rejected until then.
- `reference_point` is free text. It is recorded, not interpreted.

## Owner review (2026-11-15)

Accepted as proposed. The open points stay with the stages named: noise
temperatures in Stage 6, the F.1336 parameter list in Stage 5. A path written
with backslashes must be rejected with a message that shows the corrected
path.
