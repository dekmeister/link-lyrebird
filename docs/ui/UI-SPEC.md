# UI spec: main analysis screen, Direction C "Traceable console"

Status: approved direction, ready to build. Reference renders: `reference/C-dusk.png` (default theme), `reference/C-light.png`, `reference/C-closeup.png`. The HTML next to each PNG is the same screen as static markup. Use it for structure, spacing and copy, **not** as product code. The globe area in the references is a placeholder; everything drawn over it is the design.

## 1. Who it is for and what it must do

RF and systems engineers replay a recorded flight and ask two questions over and over: *is the link closed here?* and *why did the margin change here?* They work in long sessions, often in a dim room, on a 1920×1080 or larger monitor, offline on one machine. They distrust any number they cannot trace back to its inputs.

Direction C is organised around the second question. Every term in the link budget can be traced: its trend over time, its running effect on the level, where it lives on the globe and the path profile, and any flag that qualifies it.

## 2. Non-negotiables

1. **The core computes, the UI presents.** No physics in the front end. The one exception is drawing the first Fresnel zone when the core does not send radii (see §5.6).
2. **Units on every value**, in their own column or immediately after the number. Never infer a unit from context.
3. **Tabular, lining figures** (`font-variant-numeric: tabular-nums lining-nums`) on every number: tables, axes, readouts, tooltips. Numbers right-aligned in columns.
4. **Minus is U+2212 (−)**, not hyphen-minus. Format `-0.0` as `0.0`.
5. **One decimal place** for dB, dBW and dBi values. Other precisions are set in §8.
6. **Missing is not zero.** Show `—` with a tooltip giving the reason. Never plot a gap as a line through zero; break the line.
7. **Margin state is never shown by colour alone.** Every state uses its glyph shape and line or fill pattern too (§7).
8. **Flags appear in three places at once**: the globe, the timeline and the inspector table, with the same ID (`F1`…).
9. **Offline.** No network requests at runtime: fonts, Cesium assets, imagery and terrain are local. Cesium Ion and other online services are off unless enabled by the explicit build flag.
10. **No decoration.** No gradients, shadows for depth, illustrations, mascots or marketing copy.

## 3. Layout

Reference sizes are at 1920×1080. All panels are resizable with 5 px splitters and collapsible from their header.

```
┌ top bar 44 ─────────────────────────────────────────────────────────────────────────────┐
├rail┬ scenario 250 ─┬┬ globe (flex) ─────────────────────────┬┬ link inspector 610 ──────┤
│ 44 │ tree          ││ trace bar 32                           ││ header 32                │
│    │               ││                                        ││ link selector + state    │
│    ├ flags ────────┤│ globe + overlays                       ││ budget table             │
│    │ inbox         ││                                        ││                          │
│    │               │├ path profile 560 ┬┬ timeline (flex) ───┴┴──────────────────────────┤
│    │               ││ 262 tall         ││ controls 44 · overview ribbon · lanes           │
├────┴───────────────┴┴──────────────────┴┴────────────────────────────────────────────────┤
└ status bar 24 ──────────────────────────────────────────────────────────────────────────┘
```

| Region | Default | Min | Collapses to |
|---|---|---|---|
| Rail | 44 px | fixed | never |
| Scenario + flags column | 250 px | 200 | rail only (rail icons reopen it as a pinned panel) |
| Link inspector | 610 px | 480 | hidden; the margin state chip moves to the trace bar |
| Path profile | 560 × 262 | 360 × 180 | hidden |
| Timeline | 262 px tall | 150 | controls row only (44 px). It is never fully hidden while a scenario is open |
| Globe | the remainder | 480 × 320 | — |

**Layout presets** (segmented control in the top bar, also `1` `2` `3`):

- **Analysis**: everything shown, as in the reference.
- **Globe + timeline**: every panel collapsed except the globe and the full-width timeline. The margin chip and the flag count float top-right on the globe.
- **Review**: inspector widened to 50 %, globe smaller; for walking someone through numbers.

Panel sizes and collapse state persist per user (local settings file), not per scenario.

## 4. Time model

- One global cursor `t_s`. Every view reads it; only the timeline, step controls, keyboard and flag jumps write it.
- Playback speeds: 1×, 10×, 60×, 300×. A step is one source sample of the active link's Tx platform log.
- Cursor readout: `T+hh:mm:ss` (large), then UTC `YYYY-MM-DD hh:mm:ss UTC`, then `of hh:mm:ss`.
- When the cursor moves, the inspector, path profile and globe callout update together. While playing, the inspector may update at 10 Hz maximum, but must show the exact cursor-time values when paused.

**Keyboard** (scoped to the app container, not `window`; ignored while a text field has focus):

| Key | Action |
|---|---|
| Space | play / pause |
| ← / → | step one sample |
| Shift + ← / → | step 10 s |
| `[` / `]` | slower / faster |
| J / K | previous / next flag start |
| T | trace the selected budget row on or off; Esc clears the trace |
| F | toggle Globe + timeline preset |
| 1 2 3 | layout presets |

## 5. Components

### 5.1 Top bar (44 px)
App name, menus (File, Scenario, View, Analysis, Help), global search (platforms, links, flag IDs, budget terms), scenario name and frequency in mono, layout presets, panel toggles. No logo artwork.

### 5.2 Rail and scenario tree
- Rail icons: Scenario, Flags, Data sources, Models, Settings. The active icon uses `selection` / `selection-border`.
- Tree sections: scenario name; **Platforms** (platform → antennas); **Links**; **Data sources**.
- Each row has an eye toggle. Hiding a platform hides its antennas and links on the globe; it does not change computed results.
- Links have a radio for the **active link** (drives the inspector, profile and timeline). The active row has a 2 px inset bar and a single flag badge with the count of flags at the cursor (`◇ 2`).
- Second line in `text.secondary`: kind, antenna description, or tx → rx.

### 5.3 Flags inbox
Below the tree, with its own header (`2 at cursor · 5 total`).
- Each item: diamond glyph, `F1 · Model validity` in mono flag colour, start time right-aligned in mono, the short text, then the detail line, shown only for flags active at the cursor.
- Flags active at the cursor use `text.primary`; others use `text.secondary`.
- Click: move the cursor to the flag start, select the affected term in the inspector, and trace it.
- Wording is neutral and factual ("Attitude data missing for this interval"), never alarming ("ERROR", red banners, exclamation marks).

### 5.4 Globe (CesiumJS) overlays
The globe uses its own on-imagery palette (`globe.*` tokens) in **both** themes, because imagery does not change with the UI theme. Every line and marker drawn over imagery gets a dark casing (`globe.casing`, 3 px wider) underneath.

- **Track, past**: coloured by margin state at each sample, with the state's dash pattern (solid / 8-4 / 2-3), 2.4 px. **Track, future**: `globe.track-future`, 1.3 px, dotted. A ground-shadow polyline and a vertical drop line from the aircraft help altitude reading.
- **Link line**: Tx antenna to Rx antenna, 3 px, current state colour and dash. Midpoint label chip: state glyph, link ID, signed margin, state word.
- **Ground station**: mast glyph and label. **Buildings**: extruded footprints, neutral.
- **Flags**: the flagged track segment gets a translucent `globe.flag` halo, 11 px. A dashed tag `◇ F2 attitude missing` sits near the aircraft; a flag that applies to the propagation path is tagged on the link line (`◇ F1`).
- **Aircraft callout** (panel card): platform ID plus flag badge, then range, altitude, elevation, azimuth from Rx, heading. Values in tabular figures.
- **Overlay cards** use the UI theme (`surface.panel` at 94 % opacity, 1 px `line.rule`):
  - top-left: layer checkboxes (Imagery, Terrain, Buildings, Track, Coverage);
  - top-right: camera buttons (Follow aircraft, Top-down, Free orbit, Reset north, Measure, Globe full screen);
  - bottom-left: margin legend with glyph, line sample, word and range;
  - bottom-right: scale bar, cursor lat/lon (4 dp), height, datum.
- **Trace on globe**: corner brackets in `semantic.trace` around the traced feature, plus a short label (§6).

### 5.5 Link inspector (budget table)
Header: link selector (dropdown, `link` icon, name), `tx → rx · distance` in mono, and the **margin chip** (state glyph, word, signed margin, 1 px border in the state colour).

Columns:

| Column | Width | Content |
|---|---|---|
| Parameter | flex | label; components indented under a tree connector (`├`, `└`); Basic transmission loss has a disclosure chevron |
| ±15 min | 100 | sparkline of this term over cursor ±15 min (§5.5.1) |
| Value | 76 | right-aligned, 1 dp, U+2212 |
| Unit | 38 | dB / dBW / dBi, `text.secondary` |
| Level | 84 | running level in dBW after this contribution; `EIRP` label on the Tx gain row; blank for components and results |
| Flags | 42 | flag badges for this row |

Rows in this order: Transmit power, Feeder loss, Transmit antenna gain, Basic transmission loss (Free-space, Diffraction, Atmospheric gases, plus further components the core sends), Polarisation loss, Receive antenna gain, **Received power**, Noise, **SNR**, Required SNR, **Margin**. Results are semibold, with a rule above each. The Margin value carries its state glyph.

- **Sign convention**: losses are shown as negative contributions so the Value column sums to Received power (an open question in README; keep it switchable in code).
- **Flagged values**: dotted underline in the flag colour on the value, plus the badge in the Flags column.
- **Hover** on a row: tooltip with `provenance.summary`. **Click**: selects the row. **Enter / double-click / T**: traces it. A **provenance popover** (open with `i` or right-click) lists `inputs` as key/value pairs, the `formula` in mono and the `source_ref` as a copyable ID, plus "Copy row as text" (tab-separated, with unit).
- **Selected / traced row**: `surface.selection` background and a 2 px inset bar in `semantic.trace`.

#### 5.5.1 Sparklines
- Each sparkline uses its own y-scale. To keep that honest, the hover tooltip shows the min–max over the window with units, and a row whose range is under 0.05 dB draws a flat line in `line.decorative`.
- A vertical centre line marks the cursor; a dot marks the current value.
- Intervals with missing input (e.g. F2 attitude) get a `semantic.flag` tint at 18 %, and the line across the gap is dashed (interpolated) or broken (missing), matching how the core filled it.
- The window is ±15 min by default (setting: 5, 15 or 60 min).

### 5.6 Path profile
- Axes: distance in km along the bottom, height in m AMSL on the left. Header shows `k 4/3 · ×25` (k-factor, vertical exaggeration).
- Header line inside the plot: `Tx <platform> <antenna> · h m AMSL     Rx … · h m AMSL`.
- Terrain filled at 13 % of `text.primary` (dusk) or 10 % (light), with a 1.2 px `text.secondary` outline. Terrain from the core already includes the effective-earth bulge (`earth_bulge_included`).
- Buildings: filled blocks at 35 % of `text.primary` with a 1 px outline.
- Ray: Tx to Rx, 2 px, current state colour and dash.
- First Fresnel zone: dashed outline with a light fill. Use the core's `fresnel_r1_m` if it sends it; otherwise compute `r1 = sqrt(λ·d1·d2/d)` for drawing only.
- Diffraction edges: a circle marker with a leader line to a two-line label: `Edge 1 · ridge 4.2 km · 9.5 dB` and `clearance −6.0 m · ν 0.40`.
- **Trace**: corner brackets in `semantic.trace` around the edges when Diffraction is traced.

### 5.7 Timeline
1. **Controls row (44 px)**: step back, play/pause (primary button, inverted), step forward; speed segmented control; time readout; spacer; zoom menu (`Fit flight`, last 30 min, ±5 min around cursor, custom).
2. **Overview ribbon (12–14 px)**: the whole flight as margin-state segments (good solid at 55 %, marginal dot pattern, failed cross-hatch). The cursor is a 2 px line with a notch. The zoom window is a 1.2 px outline; drag it to pan, drag its edges to zoom.
3. **Flags lane**: one row per overlapping flag (13 px each, packed). Each flag is a diamond and ID at its start, with a dashed bracket across its interval and a light diagonal hatch down through the margin lane. Click selects the flag.
4. **Margin lane** (about 60 % of plot height): y −10 to +20 dB, gridlines every 10. Lane title `Link margin (dB)` inside, top-left. The 0 dB threshold is a 1.4 px solid line in the failed colour, labelled *below* the line on the right (`Threshold 0.0 dB`). The marginal boundary is a 1 px dotted line in the marginal colour, labelled *above* it (`Marginal 3.0 dB`). Predicted margin is a 1.4 px `text.primary` line. **Outages** use a failed cross-hatch across both lanes. The cursor has a ring marker and a value label.
5. **Received power lane** (about 40 %): y −135 to −100 dBW. Predicted is a solid line; measured is 1.4 px dots in `semantic.measured`. Inline legend: `— Predicted  ··· Measured (GCS RSSI log)`. Measured gaps are left empty (and flagged by the core, e.g. F4).
6. **Traced-term lane** (appears only while a term is traced, about 25 % of plot height, taken from the margin lane): the traced term's envelope with its own y-axis and unit, titled e.g. `Traced: Diffraction (dB)`.
7. **Axis**: time ticks every 30 min (whole flight), 5 min (under 25 min span) or 1 min, in `hh:mm` or `hh:mm:ss`. The last label right-aligns so it never clips.
8. Summary under or beside the plot: `Outage 9.4 min · Availability 95.11 % · Min margin −1.5 dB · ◇ 2 flags at cursor · 5 in flight`.

Interaction: click or drag in any lane moves the cursor; wheel zooms around the pointer; Shift + wheel pans; hover shows a crosshair readout with values for every lane at that time.

**Plot data**: request a min/max envelope per pixel column (contract `getSeries`). Draw the envelope as a filled band when one column spans more than one sample and the band exceeds 1 px, and as a line otherwise. Outages and flags come from the core as intervals computed on full-rate data, so a 1-sample dropout is always visible.

### 5.8 Trace bar and status bar
- **Trace bar** (top of the globe, 32 px): `Tracing Diffraction −9.9 dB · highlighted on globe, path profile and budget` and a **Clear trace** button. When nothing is traced it shows `Select a budget row and press T to trace it`.
- **Status bar** (24 px): Ready / Computing n % / Stale; computed time; sample counts; model names and versions; DEM resolution and k; `Offline`. Right side: flags at the cursor (`◇ F1 model validity · F2 attitude missing`).

## 6. Trace: what lights up where

Tracing is how C earns its place, so the behaviour is specified per term. Only one term can be traced at a time. Every highlight uses `semantic.trace`: corner brackets, an inset bar, or a 2 px outline, never a fill.

| Traced term | Globe | Path profile | Timeline | Tree |
|---|---|---|---|---|
| Transmit power, Feeder loss | Tx antenna marker | Tx antenna | traced-term lane | Tx antenna row |
| Transmit antenna gain | Tx antenna plus a pointing vector (az/el in the body frame) | — | lane, with flag intervals for attitude gaps | Tx antenna row |
| Basic transmission loss, Free-space | link line | ray | lane | link row |
| Diffraction | edge locations along the path, labelled | edges and clearance | lane | — |
| Atmospheric gases | — (no spatial focus; the trace bar says so) | ray | lane | — |
| Polarisation loss | both antenna markers with orientation ticks | — | lane | both antenna rows |
| Receive antenna gain | Rx antenna plus an off-boresight angle wedge | Rx antenna | lane | Rx antenna row |
| Received power, SNR, Margin | link line | — | the existing lane is emphasised; no extra lane | link row |
| Noise, Required SNR | — | — | — | — (the inspector shows provenance only) |

## 7. Encodings

### Margin state
Thresholds are per link from `scenario.thresholds` (defaults: required 0.0 dB, marginal 3.0 dB).

| State | Rule | Glyph | Line | Fill | Dusk | Light |
|---|---|---|---|---|---|---|
| Good | m ≥ marginal_db | filled circle | solid | solid | `#62aef7` | `#1f5fbf` |
| Marginal | 0 ≤ m < marginal_db | filled triangle | dash 8 4 | dots | `#f0c25a` | `#a66300` |
| Failed | m < 0 | square with cross | dash 2 3 | cross-hatch | `#e8608f` | `#9c1a4e` |

The three colours differ in lightness as well as hue (dusk relative luminance 0.40 / 0.58 / 0.28). State colours are used for graphics only; text next to a glyph uses `text.primary`.

### Flags
Dashed 1 px lavender outline with a diamond glyph and the ID, in mono. Never a fill and never red. An interval gets a light diagonal hatch (fill 10 %, lines 22 %) so it reads as weaker than an outage.

## 8. Number and text formatting

| Quantity | Format | Example |
|---|---|---|
| dB, dBW, dBi | 1 dp, U+2212, unit in its own column | `−142.0` `dB` |
| Signed margin in chips and labels | explicit sign | `+2.4 dB` |
| Distance | km, 1 dp | `38.4 km` |
| Height | m, 1 dp, datum stated | `1180.0 m AMSL` |
| Angles | deg, 1 dp | `213.4°` |
| Coordinates | 4 dp, hemisphere letter | `33.6412°S 150.2785°E` |
| Frequency | MHz, 1 dp | `2450.0 MHz` |
| Time | `T+hh:mm:ss`; UTC as ISO date + time | `T+01:42:37` |
| Counts | thin-space thousands separator | `11 560` |
| Percent | 2 dp | `95.11 %` |
| Missing | `—` plus a reason tooltip | |

Implement these as one tested formatting module. No inline `toFixed` calls in components.

## 9. Themes

- **Dusk** is the default. **Light** is the alternate; switch it under View → Theme and follow the OS setting if the user chooses Auto.
- Tokens are in `tokens/`. Components may only use tokens, never raw hex values.
- Measured contrast against `surface.panel`:

| Token | Dusk | Light |
|---|---|---|
| `text.primary` | 11.0 : 1 | 16.7 : 1 |
| `text.secondary` | 6.3 : 1 | 6.6 : 1 |
| state colours (graphics, need ≥ 3 : 1) | 4.4 to 8.4 | 4.6 to 7.6 |
| `line.decorative` | 2.6 : 1 | 2.3 : 1 |

  `line.decorative` is for gridlines and connectors only, never for text.

## 10. Accessibility

- Real `<button>`, `<input>` and `<label>` elements; `aria-label` on icon-only buttons; ARIA tree roles on the tree; `role="table"` (or a real `<table>`) on the budget.
- Visible focus ring (2 px `selection-border`); every action reachable by keyboard; tab order runs region by region.
- Each chart has a text alternative: the timeline exposes a "values at cursor" live region, updated when paused.
- Respect `prefers-reduced-motion`: no animated camera fly-tos; jump instead.
- Colour-vision check: test the screen with deuteranopia, protanopia and tritanopia simulation. States must stay distinguishable by glyph and pattern alone.

## 11. States

| State | Behaviour |
|---|---|
| No scenario | centred empty state in the globe region: "Open a scenario" and recent files; other panels collapsed |
| Loading logs | progress in the status bar; panels show skeleton rows, never zeros |
| Computing | status bar `Computing 42 %`; the timeline fills progressively; the inspector shows the last complete values with a `Stale` tag |
| Inputs changed after compute | `Stale` chip in the status bar and the trace bar, with a Recompute button |
| No measured data | the measured legend item reads `Measured (none loaded)`; no dots |
| Error in core | non-modal panel message with the core's error text and a log path; never a blank panel |

## 12. Performance targets
- Scrubbing a 3 h flight: the globe stays above 30 fps, the timeline cursor at 60 fps.
- Budget update after the cursor stops: < 50 ms (core) + < 16 ms (render).
- Timeline zoom or pan redraw: < 16 ms using envelopes; series fetch < 100 ms for 3 h at 50 Hz (540 000 samples).
- Inspector sparklines: 14 rows redrawn in < 8 ms.

## 13. Acceptance criteria
Each stage in `UI-PLAN.md` lists its tests. The screen is done when all of these pass:

1. With the fixture loaded at the cursor, the inspector shows exactly the 14 rows and values in `fixtures/c_sample_scenario.json`, with units, U+2212 and 1 dp.
2. The displayed contributions sum to the displayed Received power within 0.05 dB (automated).
3. F1 and F2 are visible at the cursor on the globe (tag), the timeline (flags lane) and the table (badges), with matching IDs.
4. A synthetic one-sample margin dip below 0 dB in a 3 h series is visible as an outage at "Fit flight" zoom.
5. In a greyscale screenshot the three margin states are still distinguishable by glyph and pattern.
6. Collapsing all panels leaves the globe and the timeline; the timeline cannot be collapsed below its controls row.
7. Zero network requests to non-localhost hosts during a full session (Playwright route assertion).
8. axe-core reports no serious or critical violations in dusk or light.
9. Every keyboard action in §4 works, and none fire while a text input has focus.
10. Tracing Diffraction highlights the edges on the globe and the profile, adds the traced-term lane, and Esc clears all three.

## 14. Out of scope here
Scenario editing in the 3D view (a stretch goal), report export layout, multi-link comparison view, coverage maps. Keep the layout able to take a fourth inspector tab later without changing regions.
