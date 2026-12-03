# 0024: Local server, stored profiles and display tiles (Stage 12)

- Status: accepted for Stage 12. Items marked "owner" were ruled on by the owner
  on 2026-12-03; items marked **review** are choices made during the work that
  the owner has not ruled on.
- Date: 2026-12-03
- Stage: 12, branch `stage-12`
- Related: decisions 0017, 0019, 0022 and 0023; design doc 12.1, 12.2, 12.6 and 13.1

## Context

PLAN.md asks for a path profile at a time, but the run folder held no profiles,
and the viewer may not trigger computation. The terrain tile format was an open
question. A globe needs a surface everywhere, and a DEM does not cover everywhere.

## Decision

1. **Full profiles are stored (owner, "as a simple start").** `profiles.parquet`
   holds every point of the profile each terrain link's model was given, at every
   step, with the Earth's bulge, the direct ray and the first Fresnel radius.
   Reduced profiles are ISSUE-013. Profiles are written chunk by chunk to a file
   beside the run folder and moved into it, so they are never all in memory.
   `compute_run` stores them only when given that file's path; the CLI always does.
2. **Terrain tiles (owner).** Our own quantized-mesh-1.0 writer in NumPy; no new
   dependency. It is written from the published README and SPECIFICATION.md of
   CesiumGS/quantized-mesh. That repository holds no licence file, so no text,
   schema or code was copied.
3. **Missing terrain in display tiles (owner).** Height 0 on the bare WGS 84
   ellipsoid, with coverage tiles (`coverage/z/x/y.png`, opaque where the DEM has
   no height). The viewer must use them to mark those places. This is an exception
   to hard rule 7 for display tiles only: no analysis reads a tile.
4. **Tile details (review).** EPSG:4326, TMS, 65 x 65 vertices, down to the DEM's
   own spacing. Vertices sample the DEM bilinearly without averaging, so a low
   zoom level can miss a narrow peak. Imagery uses the nearest pixel. More than
   100 000 tiles in a layer needs an explicit `--max-zoom`.
   Points outside a raster's extent are never sampled: low zoom levels span the
   globe, where a projected CRS is not defined.
5. **Horizon occlusion point (review).** Derived in `tiles/quantized_mesh.py`. The
   two root tiles have no valid point; theirs is NaN. CesiumJS 1.140 never treats
   NaN as occluded (`EllipsoidalOccluder.js`, read for behaviour). Stage 13 must
   check this against the CesiumJS version it vendors.
6. **Server (review).** The standard library's threading HTTP server: 127.0.0.1
   only, no host option, GET and HEAD only, files only from the bundle and the tile
   folder. A request whose `Host` header does not name the server is refused, which
   stops a web page elsewhere from reading a run through DNS rebinding.
   Amended by decision 0025: `PUT /api/settings` writes the viewer's settings file.
7. **API values (review).** Stored units (radians, not degrees), by column name. A
   missing value is null; an infinity is the text `"-inf"` or `"inf"`, because JSON
   has none. A long series comes from the stored envelopes. Measured values
   accompany steps only, because no envelope of them is stored (ISSUE-014).
   Superseded by decision 0025: their envelopes are now stored.
8. **Build option (review).** Only `LYREBIRD_ONLINE_SERVICES=on` gives the online
   bundle; `build_exe.py --online` does the same and writes `dist/lyrebird-online/`.
   The bundle is built outside the source tree, so an online build never changes
   what a source checkout serves.
9. **Content security policy (review).** `default-src 'self'` and nothing wider.
   CesiumJS may need more (for example for WebAssembly); Stage 13 adds only what it
   shows to be needed. The online build adds `https://api.cesium.com`, the default
   server in CesiumJS's `Ion.js` (read 2026-12-03), for data and images. **Open:**
   the hosts that serve ion's assets could not be confirmed from a source, so they
   are not listed, and the online build will not load ion data until they are. The
   owner or Stage 13 must supply them.

## Consequences

- Runs over terrain are larger: `docs/performance.md` has one measurement.
- How CesiumJS draws the tiles is untested until Stage 13. Until then they are
  checked by a decoder written from the published format.
- ISSUE-005 is closed. ISSUE-003 stays open in part: CI now proves that the
  firewall rule names the executable the tests ran, not that it blocks traffic.
