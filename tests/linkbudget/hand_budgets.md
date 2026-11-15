# Hand-worked link budgets (Stage 6)

Three link budgets worked from the formulas of design doc section 6, used by
`test_link_budget.py`. Each number was evaluated with a pocket-calculator
script that does not import link-lyrebird (plain `math`). Constants:
c = 299 792 458 m/s (exact), k = 1.380649e-23 J/K (exact), T_0 = 290 K.

Formulas:

- L_fs = 20 log10(4 pi d f / c)
- P_r = P_t - L_tx + G_t - L_fs - L_pol + G_r - L_rx
- T_sys = T_a + T_phys (l - 1) + l T_0 (F - 1), with l = 10^(L_rx/10), F = 10^(NF/10)
- N = 10 log10(k T_sys B / 1 mW)
- SNR = P_r + L_rx - N, M = SNR - SNR_req (or M = P_r - S in sensitivity mode)

## A: 1.35 GHz, 25 km, SNR mode

| Input | Value |
| --- | --- |
| P_t | 10 W = 10 log10(10 / 0.001) = 40.000 dBm |
| L_tx, G_t | 2 dB, 6 dBi |
| f, d | 1.35 GHz, 25 km |
| L_pol, G_r, L_rx | 0 dB, 2.15 dBi, 1.5 dB |
| NF, B, T_a, T_phys, SNR_req | 4 dB, 500 kHz, 290 K, 290 K, 9 dB |

- L_fs = 20 log10(4 pi x 25e3 x 1.35e9 / 299792458) = 123.0133 dB
- P_r = 40 - 2 + 6 - 123.0133 - 0 + 2.15 - 1.5 = -78.3633 dBm
- l = 1.41254, F = 2.51189; T_sys = 290 + 290 x 0.41254 + 1.41254 x 290 x 1.51189 = 1028.959 K
- N = 10 log10(1.380649e-23 x 1028.959 x 5e5 / 1e-3) = -111.4855 dBm
- SNR = -78.3633 + 1.5 + 111.4855 = 34.6222 dB; M = 25.6222 dB

## B: 433 MHz, 3.7 km, sensitivity mode, circular to linear

| Input | Value |
| --- | --- |
| P_t, L_tx, G_t | 30 dBm (1 W), 0.5 dB, -3 dBi |
| f, d | 433 MHz, 3.7 km |
| L_pol | circular to linear: 10 log10 2 = 3.0103 dB |
| G_r, L_rx, S | 0 dBi, 0 dB, -110 dBm |

- L_fs = 20 log10(4 pi x 3.7e3 x 433e6 / 299792458) = 96.5416 dB
- P_r = 30 - 0.5 - 3 - 96.5416 - 3.0103 + 0 - 0 = -73.0519 dBm
- M = -73.0519 - (-110) = 36.9481 dB

## C: 2.4 GHz, 120 km, SNR mode, no feeder loss, 60 degree polarisation

| Input | Value |
| --- | --- |
| P_t | 2 W = 33.0103 dBm |
| L_tx, G_t | 1 dB, 10 dBi |
| f, d | 2.4 GHz, 120 km |
| L_pol | cos^2 60 = 1/4: 10 log10 4 = 6.0206 dB |
| G_r, L_rx | 5 dBi, 0 dB (no feeder, so T_phys is not needed) |
| NF, B, T_a, SNR_req | 2 dB, 10 MHz, 150 K, 3 dB |

- L_fs = 20 log10(4 pi x 120e3 x 2.4e9 / 299792458) = 141.6356 dB
- P_r = 33.0103 - 1 + 10 - 141.6356 - 6.0206 + 5 - 0 = -100.6459 dBm
- F = 1.58489; T_sys = 150 + 0 + 1 x 290 x 0.58489 = 319.619 K
- N = 10 log10(1.380649e-23 x 319.619 x 1e7 / 1e-3) = -103.5528 dBm
- SNR = -100.6459 + 0 + 103.5528 = 2.9069 dB; M = -0.0931 dB
