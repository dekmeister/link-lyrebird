# Reference data

Reference material that may not be redistributed lives in `reference_data/`
at the repository root (git-ignored) or in the folder named by
`$RFLINK_REFERENCE_DATA`. Tests reach it through the `reference_data` pytest
fixture, which skips with the source shown below when a file is absent.
`pytest --require-reference` turns those skips into failures (stage gate).

Each entry lists the path under `reference_data/`, where to obtain the file,
its SHA-256 hash, and the stage and tests that use it.

| Path | Source | SHA-256 | Used by |
| --- | --- | --- | --- |
| `geographiclib/GeodTest-short.dat.gz` | C. F. F. Karney, "Test set for geodesics" (2010), DOI 10.5281/zenodo.32156; the 1/50 sample, from <https://sourceforge.net/projects/geographiclib/files/testdata/> | `31d376e8158f7af26277d887d7a1e7726e14d172db5a848a1730dd4886ab6121` | Stage 2: `tests/geometry/test_geodesic.py` |
| `geographiclib/GeoidHeights.dat.gz` | C. F. F. Karney, GeographicLib geoid test set: 500 000 points with EGM84, EGM96 and EGM2008 heights from NGA's harmonic synthesis programs, from the same folder | `e0b9804694b3eac78ffd0b3df9cffd30a134d72007276e732ff72f9651bc9995` | Stage 2: `tests/geometry/test_datum.py` |
| `geoid/us_nga_egm96_15.tif` | PROJ-data, <https://cdn.proj.org/us_nga_egm96_15.tif>: NGA EGM96 15-minute geoid grid converted to GeoTIFF (public domain, US government work) | `db493027562c9b004d7220fa881f5603adada4e1c5029b933fa7de4547b0e78d` | Stage 2: `tests/geometry/test_datum.py` |

The three Stage 2 files were downloaded on 2026-11-15 by the development
assistant from the sources above and their hashes recorded here; check the
hashes before relying on them.

Tolerances that come from the sources' own documentation:

- GeodTest values are exact or accurate to 1e-18 degree and 0.1 pm
  (GeographicLib documentation, "Test data for geodesics").
- The bilinear error bound for the EGM96 15' grid (maximum 1.152 m, RMS
  40 mm against the harmonic synthesis) is from the GeographicLib
  documentation, "Geoid height", table "Interpolation and quantization errors
  for geoid heights", row egm96-15.

Entries are added by the stage that first needs them.
