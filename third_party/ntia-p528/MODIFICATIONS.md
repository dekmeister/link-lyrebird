# Modifications to the NTIA P.528 reference implementation

Source: NTIA/ITS, "Recommendation ITU-R P.528-5 - U.S. Reference
Implementation", release tag v5.1 (`p528-5.1.zip` from
https://github.com/NTIA/p528/releases; its CITATION.cff still says 5.0.0).
Vendored on 2026-11-15 for link-lyrebird (decision 0014). Only `include/`, `src/`
and the licence, readme, citation and error documents were copied; the
.NET wrapper, driver program and Visual Studio projects were left out.

As the NTIA licence (LICENSE.md) asks, every change is listed here with its
date and nature.

## 2026-11-15: NakagamiRice.cpp, second interpolation term

`src/p528/NakagamiRice.cpp`, in the branch that interpolates between K values
at two time percentages:

    v1 tag:   data::K[d_K - 1], data::NakagamiRiceCurves[d_K - 1][d_p] - 1, K);
    vendored: data::K[d_K - 1], data::NakagamiRiceCurves[d_K - 1][d_p - 1], K);

The v5.1 tag reads the wrong column and subtracts 1 dB, a misplaced bracket.
The integral software published with the Recommendation
(`R-REC-P.528-5-202109-I!!ZIP-E.zip`, Source Code/src/p528/NakagamiRice.cpp)
has the vendored form, and so does every neighbouring line of the function.
The faulty term has zero weight when the time percentage is one of the
table points of P.528-5 Tables 4 and 5 (for example 1, 5, 10, 50, 95), so
it changes results only between those points.

No other change. `tests/propagation/test_p528_source.py` checks that this
copy equals the v5.1 tag except for this line, and equals the ITU integral
software except for author banners and NTIA's warning-flag additions.
