// The stored pattern of one antenna and the direction of the link in it (design doc 12.4).
import type { Api } from "./api.ts";
import { el, number, prepare, token } from "./dom.ts";
import { db, degrees, degreesTick, MISSING } from "./format.ts";
import type { Value } from "./format.ts";
import type { Store } from "./store.ts";

interface Pattern { columns: { theta_rad: number[]; phi_rad: number[]; gain_dbi: Value[] } | null; why_missing: string | null }
const RANGE_DB = 30;
const EDGE = { left: 44, right: 12, top: 12, bottom: 32 };

export function antennaView(pane: HTMLElement, store: Store, api: Api): { render: () => void } {
  const end = el("select", { "aria-label": "End of the link" }, el("option", { value: "tx" }, "Transmit antenna"), el("option", { value: "rx" }, "Receive antenna"));
  const canvas = el("canvas", { class: "pattern", role: "img" });
  const facts = el("p", { class: "facts" });
  const note = el("p", { class: "note" }, `Gain on a 2° grid, shaded over the top ${RANGE_DB} dB: lightest against the panel is ${RANGE_DB} dB or more below the peak. Theta is from the antenna's +z axis and phi from its +x axis toward +y. The grid is for drawing; the gain above is the one the budget used.`);
  pane.append(end, facts, canvas, note);
  const cache = new Map<string, Pattern | null>();

  const pattern = (antenna: string): Pattern | null => {
    const held = cache.get(antenna);
    if (held !== undefined) return held;
    cache.set(antenna, null);
    api.get<Pattern>("patterns", { antenna }).then(
      (p) => { cache.set(antenna, p); render(); },
      (error) => { cache.set(antenna, { columns: null, why_missing: String(error) }); render(); },
    );
    return null;
  };
  const render = (): void => {
    if (pane.hidden || !pane.clientWidth) return;
    const side = end.value as "tx" | "rx";
    const antenna = store.link()[side];
    const found = pattern(antenna);
    const look = store.state.display?.directions[side];
    facts.textContent = `${antenna}: theta ${degrees(look?.theta_rad)}, phi ${degrees(look?.phi_rad)}, gain ${db(look?.gain_dbi)} dBi`;
    const [g, w, h] = prepare(canvas);
    canvas.setAttribute("aria-label", `Pattern of ${antenna}. ${facts.textContent}`);
    g.font = "12px IBM Plex Sans";
    g.fillStyle = token("--text-secondary");
    if (!found?.columns) {
      g.fillText(found ? `Pattern ${found.why_missing ?? MISSING}` : "Loading the pattern", EDGE.left, 30);
      return;
    }
    const { theta_rad: theta, phi_rad: phi, gain_dbi: gain } = found.columns;
    const [width, height] = [w - EDGE.left - EDGE.right, h - EDGE.top - EDGE.bottom];
    const x = (p: number): number => EDGE.left + (p / (2 * Math.PI)) * width;
    const y = (t: number): number => EDGE.top + (t / Math.PI) * height;
    const values = gain.map(number);
    const peak = values.reduce((a, b) => Math.max(a, b), -Infinity);
    const step = Math.PI / 90;
    g.fillStyle = token("--state-good");
    values.forEach((v, i) => {
      if (Number.isNaN(v)) return;
      g.globalAlpha = Math.max(0.04, 1 - (peak - v) / RANGE_DB);
      const top = Math.max(EDGE.top, y(theta[i]! - step / 2));
      g.fillRect(x(phi[i]!), top, (step / (2 * Math.PI)) * width + 0.5, Math.min(EDGE.top + height, y(theta[i]! + step / 2)) - top + 0.2);
    });
    g.globalAlpha = 1;
    g.strokeStyle = token("--line-rule");
    g.strokeRect(EDGE.left, EDGE.top, width, height);
    g.fillStyle = token("--text-secondary");
    g.textAlign = "center";
    for (const p of [0, 90, 180, 270, 360]) g.fillText(degreesTick(p), x((p * Math.PI) / 180), h - 16);
    g.fillText("phi", EDGE.left + width / 2, h - 2);
    g.textAlign = "right";
    for (const t of [0, 90, 180]) g.fillText(degreesTick(t), EDGE.left - 5, y((t * Math.PI) / 180) + 4);
    const [lookTheta, lookPhi] = [number(look?.theta_rad), number(look?.phi_rad)];
    if (Number.isFinite(lookTheta) && Number.isFinite(lookPhi)) {
      const [cx, cy] = [x(((lookPhi % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI)), y(lookTheta)];
      for (const [colour, line] of [["--surface-panel", 5], ["--semantic-trace", 2]] as const) {
        g.strokeStyle = token(colour);
        g.lineWidth = line;
        g.beginPath();
        g.arc(cx, cy, 7, 0, 2 * Math.PI);
        g.moveTo(cx - 13, cy); g.lineTo(cx - 3, cy); g.moveTo(cx + 3, cy); g.lineTo(cx + 13, cy);
        g.moveTo(cx, cy - 13); g.lineTo(cx, cy - 3); g.moveTo(cx, cy + 3); g.lineTo(cx, cy + 13);
        g.stroke();
      }
      g.lineWidth = 1;
    }
  };
  end.addEventListener("change", render);
  store.subscribe((_, changed) => { if (changed.has("display") || changed.has("link")) render(); });
  new ResizeObserver(render).observe(pane);
  new MutationObserver(render).observe(document.documentElement, { attributeFilter: ["data-theme"] });
  return { render };
}
