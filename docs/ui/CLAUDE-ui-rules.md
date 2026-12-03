# UI rules (append to the project CLAUDE.md)

These rules apply to all front-end work. The full spec is `docs/ui/UI-SPEC.md`; the plan is `docs/ui/UI-PLAN.md`.

- **The core computes, the UI presents.** Never compute link-budget physics in the front end. If a number is missing, add it to the core API and contract (`docs/ui/contract/ui_contract.ts` plus its Python mirror) rather than deriving it in the UI. The only exception is drawing the Fresnel zone when the core doesn't send radii.
- **Formatting goes through the formatting module only.** No `toFixed` or string building of numbers in components. dB/dBW/dBi to 1 dp, minus sign U+2212, `-0.0` shown as `0.0`, `null` shown as `—` with a reason.
- **Units on every value.** **Tabular figures** (`.num` class) on every number, including axes and tooltips.
- **Tokens only.** Use CSS variables from `docs/ui/tokens/tokens.css`. No raw hex in components. Globe overlays use `--globe-*` in both themes, with a dark casing under every line.
- **Margin state = colour + glyph + pattern**, always all three: good circle/solid, marginal triangle/dash 8 4, failed crossed square/dash 2 3/cross-hatch. State colours are for graphics, not body text.
- **Flags show on the globe, the timeline and the table** with the same ID. Dashed lavender outline and diamond, never red and never a fill. Wording is neutral.
- **Plot data is a min/max envelope per pixel, built from full-rate data.** Never use LTTB, averaging or stride sampling for margin or Pr. Outages and flags are intervals from the core.
- **Offline.** No runtime requests to non-localhost hosts. Fonts, Cesium assets, imagery and terrain are local. Cesium Ion stays off unless the explicit build flag is set. Playwright tests assert this.
- **Keyboard handlers are scoped to the app root** and ignored while a text field has focus.
- **Accessibility**: real buttons and inputs, `aria-label` on icon buttons, visible focus ring, ARIA tree roles; axe-core clean (no serious or critical).
- **No decoration**: no gradients, depth shadows, illustrations, emoji or marketing copy.
- `docs/ui/reference/*.html` and `reference/generator/` are design references, **not product code**. Match their structure, spacing and copy; don't import them.
- Each stage in `UI-PLAN.md` is complete only when its listed checks pass in CI.
