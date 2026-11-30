# Reference data

Reference material that may not be redistributed lives in `reference_data/`
at the repository root (git-ignored) or in the folder named by
`$LYREBIRD_REFERENCE_DATA`. Tests reach it through the `reference_data` pytest
fixture, which skips with the source shown below when a file is absent.
`pytest --require-reference` turns those skips into failures (stage gate).

Each entry lists the path under `reference_data/`, where to obtain the file,
its SHA-256 hash, and the stage and tests that use it.

| Path | Source | SHA-256 | Used by |
| --- | --- | --- | --- |
| `geographiclib/GeodTest-short.dat.gz` | C. F. F. Karney, "Test set for geodesics" (2010), DOI 10.5281/zenodo.32156; the 1/50 sample, from <https://sourceforge.net/projects/geographiclib/files/testdata/> | `31d376e8158f7af26277d887d7a1e7726e14d172db5a848a1730dd4886ab6121` | Stage 2: `tests/geometry/test_geodesic.py` |
| `geographiclib/GeoidHeights.dat.gz` | C. F. F. Karney, GeographicLib geoid test set: 500 000 points with EGM84, EGM96 and EGM2008 heights from NGA's harmonic synthesis programs, from the same folder | `e0b9804694b3eac78ffd0b3df9cffd30a134d72007276e732ff72f9651bc9995` | Stage 2: `tests/geometry/test_datum.py` |
| `geoid/us_nga_egm96_15.tif` | PROJ-data, <https://cdn.proj.org/us_nga_egm96_15.tif>: NGA EGM96 15-minute geoid grid converted to GeoTIFF (public domain, US government work) | `db493027562c9b004d7220fa881f5603adada4e1c5029b933fa7de4547b0e78d` | Stage 2: `tests/geometry/test_datum.py` |
| `itu/R-REC-P.525-5.pdf` | Recommendation ITU-R P.525-5 (11/2024), "Calculation of free-space attenuation", <https://www.itu.int/rec/R-REC-P.525/en> | `55ff9bf5bb4534b91863fd84d760fe689e2f969b91db0ea786717fd078df1da5` | Stage 7: cited in `src/link_lyrebird/propagation/p525.py` (equation 5) |
| `itu/R-REC-P.528-5.pdf` | Recommendation ITU-R P.528-5 (09/2021), <https://www.itu.int/rec/R-REC-P.528/en> | `d174c3a86553861169f35ecf5cad468351be48a4685e28d2d3dec22fbd13c87d` | Stage 7: envelope and method cited in `src/link_lyrebird/propagation/p528.py`; Tables 4 and 5 in `tests/propagation/test_p528_source.py` |
| `itu/R-REC-P.528-5-202109-I!!ZIP-E.zip` | ITU-R P.528-5 supplement: 50 data tables and the integral software, same page | `64c28ec344773effc08db62b2c02489099bb29f051daaddd85c6b96e64b8a204` | Stage 7: `tests/propagation/test_p528_reference.py`, `test_p528_source.py` |
| `itu/R-REC-P.526-16.pdf` | Recommendation ITU-R P.526-16 (2025), "Propagation by diffraction", <https://www.itu.int/rec/R-REC-P.526/en> | `7647c3cb3873dc0389a7007f487728359551ed82468a5677b7cd09430875f23d` | Stage 8: decision 0017 (composite method, k_nu, section 4.5 and 3.2 formulas); the Stage 8 diffraction code cites its equations |
| `ntia/p528-5.1.zip` | NTIA/ITS P.528 reference implementation, release v5.1, "Source code (zip)", <https://github.com/NTIA/p528/releases> | `52e2519b6d6648bbb56e0240a28a4bb378fd7fdad89177768b32753dc7a9fd40` | Stage 7: provenance check of `third_party/ntia-p528` in `tests/propagation/test_p528_source.py` |
| `ntia/itm-1.4.zip` | NTIA/ITS ITM reference implementation, release v1.4, "Source code (zip)", <https://github.com/NTIA/itm/releases/tag/v1.4> | `db15d8773269a2aad2058fab6fbcf159440f8ffc869004ffb737b1921efe91f1` | Stage 9: provenance check of `third_party/ntia-itm` in `tests/propagation/test_itm_source.py` |
| `hfss/pyaedt-506de9bd/T04_test.ffd` | HFSS far-field export from ansys/pyaedt (MIT), commit `506de9bd1144937b0287073b432d6377ed2119ba`, <https://github.com/ansys/pyaedt>, path `tests/system/general/example_models/T04/test.ffd` | `82de5de2931846b4fbc812134016ca4543525e5bacdc5714905deaac46d960d7` | Stage 5 follow-up (ISSUE-011, decision 0020): `tests/ingest/test_hfss_ffd_reference.py` |
| `hfss/pyaedt-506de9bd/T46_eep_element_1_1.ffd` | HFSS far-field export from ansys/pyaedt (MIT), commit `506de9bd1144937b0287073b432d6377ed2119ba`, <https://github.com/ansys/pyaedt>, path `tests/system/visualization/example_models/T46/eep/element_1_1.ffd` | `a01dc9d8e92df8fed25241c107f6b7ca447e828d09852669cdc21c47ebbf9ce5` | Stage 5 follow-up (ISSUE-011, decision 0020): `tests/ingest/test_hfss_ffd_reference.py` |
| `hfss/pyaedt-506de9bd/T46_metadata_exportfield_0.ffd` | HFSS far-field export from ansys/pyaedt (MIT), commit `506de9bd1144937b0287073b432d6377ed2119ba`, <https://github.com/ansys/pyaedt>, path `tests/system/visualization/example_models/T46/metadata/Array/element_pattern/exportfield_0.ffd` | `b16a51a7df081b33dd3bd23992d6e303025cc0e22d3764d1cd95de374c28d8e1` | Stage 5 follow-up (ISSUE-011, decision 0020): `tests/ingest/test_hfss_ffd_reference.py` |
| `hfss/pyaedt-506de9bd/T46_pyaedt_exportfield_0.ffd` | HFSS far-field export from ansys/pyaedt (MIT), commit `506de9bd1144937b0287073b432d6377ed2119ba`, <https://github.com/ansys/pyaedt>, path `tests/system/visualization/example_models/T46/pyaedt_metadata/exportfield_0.ffd` | `5e087bdb538b18ba54a15237e6f22f5fbbe22fafd473bd95f2f7956a547e080e` | Stage 5 follow-up (ISSUE-011, decision 0020): `tests/ingest/test_hfss_ffd_reference.py` |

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

The four Stage 7 files were downloaded by the owner on 2026-11-15; the hashes
above are of those copies. `ntia/Release_5-1.64-bit.zip` (NTIA's prebuilt
Windows binaries) is also present but unused and was never executed.

Tolerances from the sources: the P.528-5 data tables print Lb to 0.1 dB, so
a correct value lies within 0.05 dB. The supplement's readme says they were
generated by the integral software built with Visual Studio 2019; they match
horizontal polarisation (T_pol = 0), which the text does not state.

The four HFSS samples were downloaded on 2026-11-30 by the development
assistant, unmodified, with only the local names changed;
`hfss/pyaedt-506de9bd/SOURCE.md` and `LICENSE` beside them record the source
and the MIT licence. They are third-party data and are never committed. They
appear to be array element patterns: there is no known-answer antenna among
them, and their recorded powers (radiated above incident) are not good enough
to set a gain tolerance (decision 0020).

Entries are added by the stage that first needs them.
