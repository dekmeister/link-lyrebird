# 0025: Viewer (Stage 13)

- Status: in progress. Items marked "owner" were ruled on by the owner on
  2026-12-03, in the rulings before the Stage 13 plan or in its approval. Items
  marked **review** are choices made during the work that the owner has not ruled on.
- Date: 2026-12-03
- Stage: 13, branch `stage-13`
- Related: decisions 0002, 0004, 0011, 0023 and 0024; design doc 12; the owner's
  UI handover in `docs/ui/` (Direction C, "Traceable console")

## Context

PLAN.md made Stage 13 depend on a visual direction. The owner supplied one as a
handover package, written without the design doc. Where they disagree, the
design doc holds, except where the owner ruled otherwise.

## Decision

1. **Scope (owner).** All of U0 to U8 in `docs/ui/UI-PLAN.md`, on one branch.
2. **Signs (owner).** The budget table shows losses as negative contributions.
   This is an exception, for display only, to "losses are positive dB". The core
   makes the signed rows; the stored columns and the exports keep positive losses.
3. **Power in dBm (owner)**, as in decision 0004, not the handover's dBW.
4. **Statistic (owner).** The worst sample by default, with a Worst / Best switch.
   The mean appears only for received power, SNR and margin, because the terms of a
   mean do not add up.
5. **Run data (owner).** The core stores pattern gains and building footprints for
   display, and puts boresights in the CZML.
6. **Window (owner).** pywebview on Windows, with `--browser`. Its dependency
   `clr_loader` declares no licence in its metadata; the LICENSE file in the 0.3.1
   wheel is MIT. `pywebview` 6.2.1 is BSD-3-Clause and carries the WebView2 SDK
   libraries, whose LICENSE.txt (NuGet package 1.0.4370.26, read 2026-12-03) is a
   BSD-style Microsoft licence. `bottle` and `proxy_tools` are MIT, `pythonnet` is MIT,
   `cffi` is MIT-0 and `pycparser` is BSD-3-Clause.
7. **No arguments (owner).** A start page that lists the runs in `./runs`.
8. **Front end (owner, in the plan).** TypeScript without a framework, esbuild, and
   `@cesium/engine` without `@cesium/widgets`. `viewer/package-lock.json` pins every
   package by hash. `npm ci` is a separate step; the build downloads nothing.
9. **No install scripts.** `viewer/.npmrc` sets `ignore-scripts`. The install script
   of `@ibm/plex-sans` and `@ibm/plex-mono` is `ibmtelemetry`, which hard rule 9
   forbids. It has never been run for this project.
10. **Compiling the services out.** `viewer/bundle.mjs` replaces the CesiumJS modules
    that serve an online service with stubs, and patches the few other strings that
    hold addresses. A patch that no longer matches fails the build. CesiumJS ships a
    default ion access token; it is removed from **both** bundles, and
    `tools/build_viewer.py` refuses a bundle that holds one.
11. **Policy.** CesiumJS 26.7.0 (engine) draws our tiles under the Stage 12 policy
    unchanged: no `unsafe-eval`, WebAssembly or `blob:`. Decoders for 3D model
    formats the viewer never loads start WebAssembly on import, so they are stubs.
12. **Root tiles.** Their NaN horizon occlusion point (decision 0024 item 5) is never
    treated as occluded in `@cesium/core` 0.1.3: both comparisons in
    `EllipsoidalOccluder.js` are false for NaN. The two root tiles are drawn.
13. **Display data in the run folder (review).** `patterns.parquet`: gains every 2
    degrees in theta and phi, so the peak of a very narrow beam can fall between two
    grid directions; the budget uses the pattern itself. `buildings.parquet`: the base
    is the lowest DEM height at a footprint's exterior vertices. On a DSM, or on a
    slope, that can differ from the heights the model used, which are in
    `profiles.parquet`. The results gain `bullington_distance_m` and `bullington_nu`.
    The latter has no unit, so it is the one results column without a suffix: an
    exception to design doc 13.1 and to its Stage 6 test (owner, 2026-12-03).
14. **Envelopes.** They also cover the budget terms, and measured values (ISSUE-014).
    `primary_excess_db` is `model_excess_db` less the additive models' loss.
15. **Margin states.** 0 dB and the link's optional `marginal_margin` key, default
    3.0 dB (handover). The CZML uses them with the handover's on-globe colours and
    dashes, replacing the provisional 0 and 10 dB bands of decision 0023.
16. **Boresight (review).** The antenna's +x axis, as design doc 5.1 defines it, for
    every antenna. For a monopole or dipole that is only a reference direction.
17. **Flags (review).** One interval per flag per link over consecutive steps, named
    F1, F2 and so on by start time, then link, then name. The handover numbers them
    the same way but does not say how ties go.

## Differences from the handover

| Handover | Here | Why |
| --- | --- | --- |
| Heights in m AMSL | Ellipsoidal WGS 84, datum stated | Design doc 12.2 |
| Envelope per pixel column, made on request | The stored envelopes | Design doc 11.4 |
| UI may compute the Fresnel radius | Stored radius only | Rule 1 |
| A step is one log sample | A step is one analysis step | Nothing finer is stored |
| Gaps may be dashed as interpolated | Gaps are broken lines | Rule 7 |
| Computing and Stale states, Recompute | Left out | The viewer never computes |
| Measure tool | Left out | Design doc 12.2 |
| "Coverage" layer | "No terrain data" | Coverage maps are deferred |
| Labelled diffraction edges | One Bullington point | P.526 section 4.5 has no edge list |
| 14 fixed budget rows | The rows the models produce | |
| Displayed terms sum within 0.05 dB | 0.05 dB x (rows + 1); unrounded, 1e-9 dB | Each row is rounded to 0.1 dB |
| No antenna view | A second inspector tab | Design doc 12.4 |
| File, Scenario, Analysis and Help menus | Left out; a theme control instead | They would hold compute actions |
| Five rail items | Scenario and Flags (and "Online map data" in the online build) | The rest has no page |
| Fixed y-ranges | Ranges from the stored values in view | Runs differ; a fixed range hides data |
| Edge markers with a height | The Bullington point marked by distance only | No height is stored for it |
| Ground shadow of the track | Left out; the drop line stays | Review log 8 |
| Sticky headers, 2 s edge ping and similar small motion | Left out | |
| Performance checks in CI | Optional `bench` tests | Owner, 2026-12-03 |

18. **Settings.** The server takes a random port, so browser storage would be lost at
    each start. `GET` and `PUT /api/settings` keep a fixed list of keys in
    `%APPDATA%/link-lyrebird/viewer.json` (`~/.config` elsewhere). A `PUT` needs this
    server's `Host` and `Origin` and at most 16 KB of JSON. Only the online build has
    the key `ion_token`, stored in plain text in that file, readable by its owner only
    where the system supports it (**review**). Amends decision 0024 item 6.
19. **Start page.** It lists the complete run folders in `./runs` and opens only those.
    It uses `./tiles` if that holds a `tiles.json` (**review**: the owner's ruling did
    not say where the start page gets tiles).
20. **Display terrain.** `tiles` in the API says whether the tiles were made from the
    DEM that the run used, by hash.

## Review log

On 2026-12-03 the owner asked Claude to take its recommended decisions where
confident, without further questions, and to log what matters for review at the
end. These are in addition to the items marked **review** above.

1. Test changed: the Stage 12 test that forbade the word "cesium" in the default
   bundle now checks for service addresses and tokens, because the bundle holds CesiumJS.
2. Test changed: the two CZML band tests use the new margin states (item 15).
3. Test changed: `lyrebird` with no arguments opens the viewer (design doc 12.7); the
   test that expected the help text was replaced.
4. `tools/licence_guard.py` skips a direct requirement whose marker excludes the
   platform, as it already did for indirect ones. The Windows-only packages were
   judged separately on 2026-12-03 and all passed; CI on Windows repeats it.
5. WebView2 switches (item 6): `cli/view.py` passes Chromium switches that stop
   background requests. They do not control the runtime's own updater, and whether
   each is honoured can only be checked on a Windows machine with a network monitor.
6. **Online terrain only.** With a token the online build shows ion world terrain
   (asset 1, as CesiumJS's `createWorldTerrainAsync` asks for it). Online imagery is left
   out: CesiumJS gets ion's default imagery from a third party's hosts, which the
   allow-list would have to name.
7. **The ion asset host is still unconfirmed, so online terrain does not load yet with a
   real token.** Only `https://api.cesium.com` is listed. CesiumJS 26.7.0 names
   `assets.ion.cesium.com` for a logo, and two answers on Cesium's forum (read by web
   search on 2026-12-04) disagree: one names that host, one `assets.cesium.com`. To settle
   it: open the online build with a token, read the blocked host in the browser's console,
   and add it to `viewer/online/online-hosts.json`. The tests use a mocked network and
   cannot show that the list is complete. Until then the viewer says that online terrain
   did not load and keeps the local terrain.
8. **Ground shadow left out.** It needs classified ground polylines, whose worker is not in
   the bundle's list. The drop line shows the height instead.
9. **The globe draws only when something changes** (Cesium's request-render mode), to spare
   weak machines. Platforms move smoothly while playing.
10. **The callout's drop line and "display terrain at the pointer"** use the drawn terrain,
    which is simplified. They are for the eye; the second is labelled as display terrain.
    The scale bar is also measured on the drawn surface. Design doc 12.2 says the viewer
    does not measure results: please confirm that these three are acceptable.
11. **Screenshot baselines** in `tests/viewer/baselines/` (scenario, inspector, profile and
    timeline, both themes) were made by this branch and **have not been reviewed by a
    person**. They are compared on Linux only, because font rendering differs. The globe has
    no baseline: its tests check drawn colours and entities.
12. **J and K** go to the flags of the active link only.
13. Test changed: the frozen run test and the serial / parallel test now also pass the
    pattern and building tables to `write_run`, so they compare those as well.
14. For Stage 14 (notices): the npm packages `mersenne-twister` and `bitmap-sdf`, which
    are in the bundle, ship no licence file. The fonts' OFL text must go with every bundle.
    **No notices are in the executable yet, so it must not be released before Stage 14.**
15. The performance targets of UI-SPEC section 12 have no `bench` tests yet. They are
    optional by the owner's ruling, and no machine figures exist.
16. The embedded window test is for Windows and skips if the WebView2 folder is absent.
17. Where the system names no settings or home folder, settings last for one session. CI's
    Windows executable test found that `lyrebird serve` crashed there.
18. The browser tests draw text without hinting or subpixel colour, so that the baselines
    can be compared between Linux machines.
