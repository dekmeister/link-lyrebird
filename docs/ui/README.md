# UI handover: Direction C "Traceable console"

The design package for the main analysis screen of the open-source RF link analysis tool, written for Claude Code to build from. Drop this folder into the repo as `docs/ui/`.

![Dusk theme](reference/C-dusk.png)

## How to use it with Claude Code

1. Copy this folder to `docs/ui/` in the repo.
2. Append `CLAUDE-ui-rules.md` to the project `CLAUDE.md`.
3. Merge the stages in `UI-PLAN.md` (U0 to U8) into `PLAN.md`, after the core stage that can return a budget and series for one link. U0 and U1 can start earlier, because they run on the fixture.
4. Settle the open decisions below (or tell Claude Code which defaults to take), then start at U0.

A starting prompt for Claude Code:

> Read `docs/ui/README.md`, `docs/ui/UI-SPEC.md` and `docs/ui/UI-PLAN.md`. Implement stage U0 only. Use the tokens in `docs/ui/tokens/` and look at `docs/ui/reference/C-dusk.png` for intent. Make the U0 checks pass and stop.

## What's in the folder

| Path | What it is |
|---|---|
| `UI-SPEC.md` | The full screen spec: layout, time model, every component, the trace map, encodings, formatting, themes, accessibility, states, performance, acceptance criteria |
| `UI-PLAN.md` | Stages U0 to U8, each with automated checks |
| `CLAUDE-ui-rules.md` | Short, enforceable rules to append to `CLAUDE.md` |
| `contract/ui_contract.ts` | TypeScript types for the data the UI needs from the Python core, plus the API surface. Mirror it in Python |
| `fixtures/c_sample_scenario.json` | A consistent sample scenario (one 3 h 12 min flight, link L1 at 2450 MHz, budget, 5 s series, per-term series, outages, flags F1 to F5, path profile) with invariants; `test_fixture_invariants.py` checks them with pytest |
| `tokens/tokens.json`, `tokens/tokens.css` | Colour (dusk and light), on-globe palette, state encodings, type, spacing, sizes. CSS variables keyed by `[data-theme]` |
| `reference/C-dusk.png`, `C-light.png`, `C-closeup.png` | Renders of the approved design at 1920×1080 (the close-up at 1440×1520) |
| `reference/*.html` | The same screens as static HTML, for structure and copy. Not product code |
| `reference/generator/` | The Python scripts that produced the mockups and the fixture data (geometry, sample curves). Reference only |

## Decisions already made (from the design round)
- Direction C layout and behaviour, with dusk as the default theme and light as the alternate.
- Losses are shown as signed (negative) contributions so the Value column sums. Keep this switchable in code (see open question 3).
- Margin states: good ≥ 3.0 dB, marginal 0 to 3.0 dB, failed < 0 dB, per-link configurable. Each state is encoded by glyph and line pattern as well as colour.
- The globe overlay palette doesn't change with theme, and every line over imagery gets a dark casing.
- Plots use min/max envelopes from full-rate data; outages and flags are intervals computed in the core.
- Fonts: IBM Plex Sans and IBM Plex Mono, bundled (OFL-1.1).

## Open decisions for you
1. **Front-end framework.** The spec is framework-agnostic. A light option suits a single-window, offline tool packaged into a Windows exe: Svelte, or plain TypeScript with Web Components. Pick before U0.
2. **Transport between the Python core and the UI.** Either a local HTTP server bound to 127.0.0.1, or the webview's JS bridge (if you package with pywebview or similar). The `CoreApi` interface in the contract works for both.
3. **Sign convention.** Signed contributions (current) or positive loss magnitudes with a separate operator column.
4. **Measured signal calibration.** The Pr lane assumes measured RSSI has already been converted to dBW at the same reference point as predicted. Decide where that calibration lives (probably the core, as a per-log config) and how it's shown in provenance.
5. **Sparkline window.** Fixed ±15 min (current), or tied to the timeline zoom.
6. **Timeline plotting.** Hand-rolled canvas, or a small MIT-licensed library such as uPlot. Either works with the envelope contract.

## Licences to keep compatible
CesiumJS (Apache-2.0), IBM Plex (OFL-1.1), uPlot if used (MIT), Playwright (Apache-2.0) and axe-core (MPL-2.0) as dev dependencies. All are compatible with an open-source release.

## Known gaps in the references
- The globe is a placeholder drawing. Cesium will render the real thing; the overlays, encodings and cards are what to match.
- The references show the trace for one term (Diffraction). The full trace behaviour is the table in UI-SPEC §6, including the traced-term timeline lane, which the mock doesn't show.
- Sample values are invented but internally consistent. Don't use them to validate propagation models.
