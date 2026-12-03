# UI build plan: Direction C

Merge these stages into the project `PLAN.md` after the core can produce a budget and series for one link. Each stage ends with automated checks that must pass before the next starts. Stage IDs are prefixed `U` so they don't clash with the core plan.

Test tooling assumed: Vitest (or similar) for unit tests, Playwright for browser tests (headless Chromium, 1920×1080, route interception), axe-core for accessibility, and pytest on the Python side. All of them run offline once installed.

---

## U0: Shell, tokens, layout
Build the application frame with empty panels: top bar, rail, scenario column, globe region (blank canvas), link inspector, path profile, timeline, status bar. Load `tokens/tokens.css`, bundle the IBM Plex woff2 files locally, add the theme switch (dusk default, light, auto), 5 px splitters with min sizes, collapse buttons, the three layout presets, and persisted panel sizes.

**Verify**
- Playwright at 1920×1080: every region's bounding box is within ±2 px of the defaults in UI-SPEC §3, in both themes.
- Collapse every panel: only the globe and timeline remain; the timeline's height is still ≥ 44 px.
- Dragging a splitter beyond its min size clamps.
- Network: zero requests to non-localhost hosts (assert in a `page.route('**')` handler).
- `document.fonts.check('13px "IBM Plex Sans"')` is true without network.
- A lint rule or grep test fails the build on raw hex colours in component code outside `tokens/`.

## U1: Contract, fixture server, formatting
Add `contract/ui_contract.ts` and a Python mirror (dataclasses or pydantic). Write a dev-only fixture adapter that implements `CoreApi` from `fixtures/c_sample_scenario.json`, building envelopes from the 5 s series. Write the formatting module (UI-SPEC §8).

**Verify**
- The fixture validates against both the TS types (e.g. zod, or a type-check script) and the Python model.
- Every fixture invariant listed in the fixture passes, on both sides.
- Formatting unit tests cover U+2212, `-0.0 → 0.0`, rounding half away from zero at 1 dp, `null → —`, thin-space thousands, and coordinates with hemisphere letters.

## U2: Time model and timeline
Build the cursor store, playback, step and speed controls, and the keyboard map scoped to the app root. Build the timeline: overview ribbon, packed flags lane, margin lane with both threshold lines and their labels, the Pr lane with predicted line and measured dots, outages, axis ticks, crosshair readout, zoom and pan.

**Verify**
- Unit: the envelope builder keeps a single-sample dip (inject `−5 dB` at one sample in 540 000; the min of its column is `−5`).
- Unit: flags-lane packing puts F2 (inside F1) on row 2.
- Playwright: Space toggles playback; ← / → move exactly one sample; J / K land on flag starts; keys are ignored while the search input has focus.
- Playwright: at Fit flight, three outage hatches exist at the fixture outage intervals (±1 px).
- Screenshot comparison against a committed baseline of the timeline only (not the mock PNG).

## U3: Link inspector
Build the link selector, margin chip and budget table with all columns, expand/collapse for Basic transmission loss, flagged-value underline and badges, running level, sparklines (self-scaled, flat when the range is under 0.05 dB, flag tint), hover tooltip, provenance popover, copy row.

**Verify**
- Playwright: 14 rows with the fixture's labels, values, units and order; every value cell computes to `tabular-nums`.
- The sum of displayed contributions equals the displayed Received power within 0.05 dB (parse the DOM text, not the fixture).
- The Margin row has the triangle glyph and the chip reads `Marginal +2.4 dB`.
- Rows `gtx`, `btl` and `dif` have flag badges; no other rows do.
- Collapsing Basic transmission loss hides exactly three rows.

## U4: Path profile
Render from the `PathProfile` payload: axes, terrain, buildings, ray in state colour and dash, Fresnel zone, edge markers and labels, header line.

**Verify**
- Unit: the drawing-only r1 at the midpoint of the fixture path is 34.3 m ± 0.1.
- Playwright: two edge labels present; the ray dash pattern matches the state (marginal = `8 4`).
- Labels don't overlap: a bounding-box intersection test across all text nodes in the SVG at the default size and at the minimum size.

## U5: Scenario tree and flags inbox
Build the tree with sections, eye toggles, the active-link radio and the flag count badge. Build the flags inbox, with active-at-cursor styling and click-to-jump.

**Verify**
- Hiding UA-01 hides its antennas' rows and L1 to L3 on the globe (checked via the globe adapter's entity visibility), and does not change inspector values.
- Clicking F2 moves the cursor to 01:42:10, selects the Transmit antenna gain row, and starts a trace.
- The tree is keyboard navigable (arrows, Enter, Space on the eye toggle) with correct ARIA tree roles.

## U6: Globe (CesiumJS, offline)
Configure Cesium with no Ion token, local imagery (GeoTIFF or local tiles) and local terrain. Draw the track (past by state, with casing and dash; future dotted), ground shadow, drop line, link line plus midpoint chip, ground station, buildings, flag halos and tags, aircraft callout, overlay cards, and the camera modes.

**Verify**
- Zero non-localhost requests during load and 60 s of playback.
- Entity check: past-track polylines carry the correct material per state segment for the fixture; the link line material is marginal at the cursor.
- Picking the aircraft opens the callout; picking the link selects L1.
- The frame-rate probe during 300× playback stays above 30 fps on the reference machine (record the machine spec in the test).

## U7: Trace
Implement the trace map in UI-SPEC §6 across the globe, profile, timeline (traced-term lane) and tree, plus the trace bar and Esc to clear.

**Verify**
- For each row in the §6 table: trace it, then assert the expected highlight elements exist in each view and nothing is highlighted elsewhere.
- Esc clears every highlight and removes the traced-term lane.

## U8: States, accessibility, performance
Build the empty, loading, computing, stale and error states (UI-SPEC §11), the reduced-motion handling and the live region.

**Verify**
- axe-core: no serious or critical findings in dusk and light, at the cursor and with a popover open.
- Greyscale screenshot test: the three state glyphs are present and different shapes in the legend, table and ribbon.
- Performance benchmarks from UI-SPEC §12, recorded to a JSON file and compared to thresholds in CI.
