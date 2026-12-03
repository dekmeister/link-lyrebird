# Fixture: c_sample_scenario.json

A synthetic, internally consistent scenario for UI development and tests. Do not use it to validate propagation physics.

- **Flight**: 03:12:40 (11 560 s). Cursor at T+01:42:37 (6157 s).
- **Link L1**: ANT-UA-1 → ANT-GS-1, 2450.0 MHz, 5.0 MHz, 38.4 km at the cursor.
- **Budget at the cursor**: 10.0 − 2.1 + 2.0 − 142.0 − 0.5 + 14.0 = −118.6 dBW received power. Noise −133.0 dBW, so SNR 14.4 dB. Required SNR 12.0 dB, so margin +2.4 dB (marginal).
- **Basic transmission loss**: free-space −131.9 + diffraction −9.9 + gases −0.2 = −142.0 dB.
- **Series**: 5 s steps (2313 samples) of `margin_db`, `pr_pred_dbw` and `pr_meas_dbw` (null during the logged gap 7400–7900 s), plus `term_series` for the eight contribution terms. The terms sum to `pr_pred_dbw`.
- **Outages**: 3 intervals, 566 s in total (availability 95.11 %). Minimum margin −1.5 dB.
- **Flags**: F1 (model validity, 5700–6680 s) and F2 (attitude missing, 6130–6235 s) are active at the cursor. F3 to F5 are elsewhere in the flight.
- **Path profile**: terrain in m AMSL with the k = 4/3 bulge already included, one building at 1.1 km, and two diffraction edges (ridge 4.2 km, clearance −6.0 m, ν 0.40, 9.5 dB; building 1.1 km, 0.4 dB).

The `invariants` array in the JSON lists the checks tests should run.
