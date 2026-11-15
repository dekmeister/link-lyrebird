# 0007: Datum handling: transformation choice, default CRS, height datum names, geoid grids

- Status: accepted with amendments (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 2

## Context

Design doc section 4.2 accepts any EPSG CRS, treats WGS 84, ITRF2014 and
GDA2020 as equivalent, and requires older datums such as GDA94 to be
transformed. Section 4.3 requires every height to declare its datum and
orthometric heights to be converted with a named geoid grid. Stage 2 found
four gaps:

1. **PROJ's direct path is a null transformation.** Asked for GDA94 to
   WGS 84, PROJ (9.8, EPSG database) picks "GDA94 to WGS 84 (1)", a null
   operation with 3 m accuracy, because WGS 84 is a datum ensemble. The
   coordinates would pass through unchanged, which is exactly what the
   Stage 2 exit criterion forbids. NAD83 and ETRS89 behave the same way.
   Paths through ITRF2014 are time-dependent and PROJ silently uses the
   reference epoch when no coordinate epoch is given.
2. **No default horizontal CRS was stated**, but the design doc example gives
   a fixed position as plain latitude and longitude.
3. **Height datum names were not defined.** The example uses
   `WGS84_ellipsoid`, `AHD` and `EGM2008`.
4. **The example could not be resolved**: it uses AHD and EGM2008 heights
   but names no geoid grid, although section 9 says the environment holds
   the geoid grid.

## Decision

1. **Transformation choice.** A CRS whose datum is WGS 84, GDA2020 or
   ITRF2014 passes through unchanged. Any other geographic CRS is transformed
   to whichever of those three PROJ reaches most accurately, using only
   operations that PROJ states an accuracy for, better than 1 m, that are not
   null operations and not time-dependent. If none qualifies, the CRS is
   rejected with a message saying to transform the data first. GDA94 goes to
   GDA2020 by "GDA94 to GDA2020 (1)" (the 7-parameter conformal Helmert,
   1 cm). NAD83 and ETRS89 are rejected. Projected, geocentric and compound
   CRSs are rejected for positions. (`link_lyrebird/geometry/datum.py`)
2. **Default horizontal CRS.** A position or trajectory that names no `crs`
   is WGS 84 (EPSG:4326). This keeps the design doc example valid. Heights
   still have no default.
3. **Height datum names.** `WGS84_ellipsoid`: height above the WGS 84
   ellipsoid; only valid with a WGS 84-equivalent CRS. `ellipsoidal`: height
   above the declared CRS's ellipsoid, transformed with it (3D). Any other
   name is orthometric and must have a grid in `environment.geoid_grids`.
4. **Geoid grids.** `environment.geoid_grids` maps orthometric datum names to
   grid files (GTX or GeoTIFF, read by PROJ's `vgridshift`). h = H + N, with
   N at the horizontally transformed position; the grid's frame is taken as
   WGS 84-equivalent. A point outside the grid is an error. The grid path is
   quoted in the PROJ pipeline so spaces and non-ASCII characters work; a
   path with a double quote is rejected.
5. **The design doc example** gains
   `geoid_grids: {AHD: geoid/AUSGeoid2020_20180201.gtx, EGM2008: geoid/us_nga_egm08_25.tif}`.
   Sections 4.2 and 4.3 gain one appended bullet each for items 1 to 3.
6. **Load-time checks.** `lyrebird validate` checks every CRS code against
   PROJ's database and every height datum against the rules above. It does
   not open grid files, which are data files.
7. **PROJ network access** is switched off when the datum module is imported,
   even if `PROJ_NETWORK=ON` is set. PROJ downloads through libcurl, which
   the test suite's socket guard cannot see, so a test runs a subprocess
   with `PROJ_NETWORK=ON` and checks that the switch holds.
8. **pyproj** (MIT, bundling PROJ, MIT) joins the core dependencies, as design
   doc section 15 planned. It pulls in **certifi** (MPL-2.0), which pyproj
   uses only for network downloads. The licence guard passes it with a
   weak-copyleft warning under decision 0002; see ISSUE-001.

## Consequences and open points for the owner

- European (ETRS89) and North American (NAD83) users must transform their
  data to WGS 84, ITRF2014 or GDA2020 before use. Supporting them properly
  needs a coordinate epoch per input, which the schema does not have.
- GDA2020 is treated as WGS 84 as the design doc states; by 2026 the
  Australian plate has moved about 0.4 m since GDA2020's 2020.0 epoch. This
  is inside the design doc's "well under a metre".
- The GRS80 ellipsoid of GDA94 and GDA2020 differs from WGS 84 by 0.1 mm in
  the semi-minor axis; positions are converted to ECEF with the WGS 84
  ellipsoid in all cases.
- More accurate GDA94 to GDA2020 operations (with the NTv2 distortion grid)
  exist but need grid files; PROJ lists them as unavailable and they are
  recorded in `HorizontalTransform.unavailable`, so a later stage can report
  them in the manifest.

## Owner review (2026-11-15)

Accepted. WGS 84 is the default horizontal CRS. ETRS89, NAD83 and other
datums that need a coordinate epoch are deferred beyond v1 and recorded as a
known gap (ISSUE-010, deferred). The design doc states why GDA2020 is treated
as WGS 84 (section 4.2): the frames differ by plate motion since GDA2020's
2020.0 epoch, about 0.4 m by 2026, which is well inside the design doc's
"well under a metre" and small against the scale of the link geometry.
