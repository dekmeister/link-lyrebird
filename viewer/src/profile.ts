// The stored path profile at the cursor's step (docs/ui/UI-SPEC.md section 5.6).
import { DASH, el, number, px, svg, ticks } from "./dom.ts";
import { db, fixed, height, km, metres, nu, tick } from "./format.ts";
import type { Layout } from "./layout.ts";
import type { Store } from "./store.ts";
import { tracedParts } from "./trace.ts";

const EDGE = { left: 46, right: 16, top: 44, bottom: 26 };

/** Corner brackets round a box: the trace mark everywhere. */
export function brackets(x: number, y: number, w: number, h: number): SVGElement {
  const c = 6;
  const corner = (cx: number, cy: number, sx: number, sy: number): string =>
    `M${px(cx + sx * c)} ${px(cy)}H${px(cx)}V${px(cy + sy * c)}`;
  return svg("path", { class: "trace-mark", d: corner(x, y, 1, 1) + corner(x + w, y, -1, 1) + corner(x, y + h, 1, -1) + corner(x + w, y + h, -1, -1) });
}

export function profilePanel(store: Store, layout: Layout): void {
  const region = layout.regions.profile;
  const about = el("span", { class: "about" });
  const box = el("div", { class: "plot" });
  region.append(el("div", { class: "panel-header" }, el("h2", {}, "Path profile"), el("span", { class: "spacer" }), about, layout.collapse("profile_open", "path profile")), box);

  const render = (): void => {
    const { profile, display } = store.state;
    const [w, h] = [box.clientWidth, box.clientHeight];
    if (!w || !h) return;
    const k = store.manifest.terrain?.k_factor;
    if (!profile?.columns || !profile.drawing) {
      about.textContent = "";
      box.replaceChildren(el("p", { class: "empty" }, profile ? `No path profile: ${profile.why_missing ?? "missing"}` : "Loading the profile"));
      return;
    }
    const d = profile.columns.distance_m!.map(number);
    const ray = profile.columns.ray_height_m!.map(number);
    const curves = Object.fromEntries(Object.entries(profile.drawing).map(([name, v]) => [name, v.map(number)])) as Record<keyof typeof profile.drawing, number[]>;
    const building = profile.columns.building!.map(number);
    const length = d.at(-1)!;
    const all = [...ray, ...curves.surface_m, ...curves.fresnel_high_m].filter(Number.isFinite);
    const [least, most] = [Math.min(...all), Math.max(...all)];
    const pad = Math.max(5, (most - least) * 0.08);
    const [low, high] = [least - pad, most + pad];
    const [width, tall] = [w - EDGE.left - EDGE.right, h - EDGE.top - EDGE.bottom];
    const x = (m: number): number => EDGE.left + (length > 0 ? m / length : 0) * width;
    const y = (m: number): number => EDGE.top + (1 - (m - low) / (high - low)) * tall;
    // Exaggeration of the drawing: pixels per metre up over pixels per metre along.
    about.textContent = `k ${k === undefined ? "—" : fixed(k, 2)} · ×${fixed((tall / (high - low)) / (width / length), 0)}`;
    about.title = "Effective Earth radius factor and vertical exaggeration";
    const line = (values: number[], from = 0, to = values.length): string => {
      let path = "";
      let pen = false;
      for (let i = from; i < to; i += 1) {
        if (!Number.isFinite(values[i]!)) { pen = false; continue; }
        path += `${pen ? "L" : "M"}${px(x(d[i]!))} ${px(y(values[i]!))}`;
        pen = true;
      }
      return path;
    };
    /** Closed shapes between a curve and the bottom, one per unbroken stretch. */
    const filled = (top: number[], bottom: number[] | null, keep: (i: number) => boolean): string => {
      let path = "";
      for (let i = 0; i < d.length; ) {
        if (!Number.isFinite(top[i]!) || !keep(i)) { i += 1; continue; }
        let j = i;
        while (j < d.length && Number.isFinite(top[j]!) && keep(j)) j += 1;
        path += line(top, i, j).replace(/^M/, path ? " M" : "M");
        for (let n = j - 1; n >= i; n -= 1) path += `L${px(x(d[n]!))} ${px(bottom ? y(bottom[n]!) : EDGE.top + tall)}`;
        path += "Z";
        i = j;
      }
      return path;
    };
    const state = display?.state ?? "no_data";
    const picture = svg("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": `Path profile, ${km(length)}, clearance ${metres(profile.clearance_m)}` });
    const text = (tx: number, ty: number, content: string, anchor = "start", kind = ""): SVGElement =>
      svg("text", { x: px(tx), y: px(ty), "text-anchor": anchor, class: kind || null }, content);
    const heights = ticks(low, high, Math.max(2, Math.floor(tall / 40)));
    heights.forEach((v) => picture.append(svg("path", { class: "grid", d: `M${EDGE.left} ${px(y(v))}H${EDGE.left + width}` }), text(EDGE.left - 5, y(v) + 4, tick(v, (heights[1] ?? v + 1) - heights[0]!), "end", "num")));
    const along = ticks(0, length / 1000, Math.max(2, Math.floor(width / 70)));
    along.forEach((v) => { if (x(v * 1000) < w - 40) picture.append(text(x(v * 1000), h - 8, tick(v, (along[1] ?? v + 1) - along[0]!), "middle", "num")); });
    picture.append(text(w - 4, h - 8, "km", "end"));
    const link = store.link();
    picture.append(
      text(6, 15, `Tx ${link.tx} · ${height(ray[0])}`), text(6, 30, `Rx ${link.rx} · ${height(ray.at(-1))}`),
      svg("path", { class: "terrain", d: filled(curves.terrain_m, null, () => true) }), svg("path", { class: "terrain-line", d: line(curves.terrain_m) }),
      svg("path", { class: "building", d: filled(curves.surface_m, curves.terrain_m, (i) => building[i] === 1) }),
      svg("path", { class: "fresnel", d: filled(curves.fresnel_high_m, curves.fresnel_low_m, () => true) }),
      svg("path", { class: `ray ${state}`, d: line(ray), "stroke-dasharray": DASH[state].join(" ") || null, "data-state": state }),
    );
    if (curves.terrain_m.some(Number.isNaN)) picture.append(text(w - 6, 15, "Gaps: the DEM has no height there", "end"));
    const at = number(profile.bullington_distance_m);
    const traced = tracedParts(store).profile;
    if (Number.isFinite(at)) {
      // P.526 section 4.5 gives one equivalent point, and no height is stored for it.
      const right = at > length * 0.6;
      const label = (dy: number, content: string): SVGElement => text(x(at) + (right ? -8 : 8), EDGE.top + dy, content, right ? "end" : "start", "edge-label");
      picture.append(svg("path", { class: "edge", d: `M${px(x(at))} ${EDGE.top}V${EDGE.top + tall}` }),
        label(12, `Bullington point ${km(at)} · ${db(profile.additive_loss_db)} dB`),
        label(26, `clearance ${metres(profile.clearance_m)} · ν ${nu(profile.bullington_nu)}`));
      if (traced.includes("edge")) picture.append(brackets(x(at) - 9, EDGE.top, 18, tall));
    }
    if (traced.includes("ray")) picture.append(brackets(EDGE.left, Math.min(y(ray[0]!), y(ray.at(-1)!)) - 8, width, Math.abs(y(ray[0]!) - y(ray.at(-1)!)) + 16));
    if (traced.includes("tx")) picture.append(brackets(x(0) - 8, y(ray[0]!) - 8, 16, 16));
    if (traced.includes("rx")) picture.append(brackets(x(length) - 8, y(ray.at(-1)!) - 8, 16, 16));
    box.replaceChildren(picture);
  };
  store.subscribe((_, changed) => { if (["profile", "display", "traced"].some((k) => changed.has(k as "profile"))) render(); });
  new ResizeObserver(render).observe(box);
}
