# 0004: dBm as the internal power reference

- Status: accepted (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 1 (resolves the PLAN.md open question that blocked it)

## Context

The design doc proposed dBW for internal power levels and listed dBm as an
open question (section 16). dBm matches common radio practice: datasheets,
receiver sensitivities and logged RSSI are normally given in dBm.

## Decision

- Power levels are held internally in dBm, with the suffix `_dbm` (for
  example `rx_power_dbm`, `tx_power_dbm`, `noise_power_dbm`).
- Linear power, used whenever powers are summed, is in watts with the suffix
  `_w`. The conversion is P_dBm = 10 log10(P_W / 1e-3 W).
- dBW is accepted and produced only at the boundaries (config, exports, UI).
- Gains (`_dbi`) and losses or ratios (`_db`) are unchanged.

## Consequences

- Design doc section 3 (units table and preamble), section 6 (link budget
  table and noise formula), section 13 (column name example) and section 16
  are updated in the same change. CLAUDE.md hard rule 2 lists `_w` and `_dbm`
  in place of `_dbw`.
- The Stage 6 thermal-noise exit criterion becomes -113.98 dBm for 290 K and
  1 MHz. It is the same physical value as the former -143.98 dBW, and the
  derivation is in PLAN.md.
- The suffix `_w` is new. The design doc already required summing in linear
  watts but gave no suffix for it.
- dBm is not an SI unit, and neither was dBW. The design doc now states power
  level as the one named exception to "SI internally".
