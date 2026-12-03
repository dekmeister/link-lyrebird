// Playback controls, overview ribbon and the plotted lanes (docs/ui/UI-SPEC.md section 5.7).
// The lines are the stored steps or the stored envelopes: nothing is thinned or averaged here.
import type { Api, Flag, Series, Span } from "./api.ts";
import { button, el, number, px, svg, ticks } from "./dom.ts";
import { clock, db, duration, elapsed, percent, tick, utc } from "./format.ts";
import type { Terms } from "./inspector.ts";
import type { Layout } from "./layout.ts";
import type { Store } from "./store.ts";
import { SPEEDS } from "./store.ts";
import { tracedParts } from "./trace.ts";

const EDGE = { left: 52, right: 14 };
const icon = (d: string): SVGElement => svg("svg", { viewBox: "0 0 14 14", width: 14, height: 14, class: "icon solid", "aria-hidden": "true" }, svg("path", { d }));

/** Rows for overlapping intervals: each goes in the first row where it fits. */
export function pack(spans: Span[], gap_s = 0): number[] {
  const ends: number[] = [];
  return spans.map((s) => {
    let row = ends.findIndex((end) => end + gap_s <= s.start_s);
    if (row < 0) row = ends.length;
    ends[row] = s.end_s;
    return row;
  });
}

interface Band { from: number[]; to: number[]; low: number[]; high: number[]; gap: boolean[] }
function band(columns: Record<string, unknown[]>, low: string, high: string, missing?: unknown[]): Band | null {
  const [a, b] = [columns[low], columns[high]];
  const from = columns.time_first_s ?? columns.time_s;
  if (!a || !b || !from) return null;
  const lows = a.map(number);
  return { from: from.map(number), to: (columns.time_last_s ?? from).map(number), low: lows, high: b.map(number), gap: lows.map((v, i) => Number.isNaN(v) || number(missing?.[i] ?? 0) > 0) };
}

export function timeline(store: Store, api: Api, layout: Layout, terms: Terms): void {
  const region = layout.regions.timeline;
  const play = button("Play", () => store.set({ playing: !store.state.playing }), { class: "primary" }, icon("M3 1l9 6-9 6z"));
  const speeds = SPEEDS.map((s) => button(`${s}×`, () => store.set({ speed: s })));
  const when = el("span", { class: "when num" });
  const whenUtc = el("span", { class: "id about" });
  const zoom = el("select", { "aria-label": "Zoom" }, ...[["fit", "Fit flight"], ["last", "Last 30 min"], ["around", "±5 min around cursor"], ["custom", "Custom"]].map(([value, label]) => el("option", { value: value! }, label!)));
  zoom.addEventListener("change", () => {
    const t = store.state.time_s;
    if (zoom.value === "fit") store.zoom(store.first_s, store.last_s);
    if (zoom.value === "last") store.zoom(store.last_s - 1800, store.last_s);
    if (zoom.value === "around") store.zoom(t - 300, t + 300);
  });
  const controls = el("div", { class: "timeline-controls" },
    button("Back one step", () => store.stepBy(-1), {}, icon("M2 2h2v10H2zM12 2v10L5 7z")), play,
    button("Forward one step", () => store.stepBy(1), {}, icon("M10 2h2v10h-2zM2 2l7 5-7 5z")),
    el("div", { class: "segmented", role: "group", "aria-label": "Speed" }, ...speeds),
    when, whenUtc, el("span", { class: "spacer" }), zoom);
  const plot = el("div", { class: "plot" });
  const summary = el("p", { class: "summary" });
  const live = el("p", { class: "visually-hidden", "aria-live": "polite" });
  region.append(controls, plot, summary, live);

  let series: Series | null = null;
  let wanted = "";
  let problem = "";
  const load = async (): Promise<void> => {
    const { link, from_s, to_s } = store.state;
    const request = { link, from_s, to_s, max_points: Math.max(200, Math.min(20000, 2 * plot.clientWidth)) };
    const id = JSON.stringify(request);
    if (id === wanted || !plot.clientWidth) return;
    wanted = id;
    try {
      const reply = await api.get<Series>("series", request);
      if (id !== wanted) return; // a later request replaced this one
      series = reply;
      problem = "";
    } catch (error) {
      series = null;
      problem = String(error);
    }
    draw();
  };

  let x = (t: number): number => t;
  let back = (p: number): number => p;
  let cursor: SVGElement | null = null;
  let lanes: { name: string; unit: string; top: number; height: number; y: (v: number) => number; row: string; bands: [string, Band][] }[] = [];

  const draw = (): void => {
    const [w, h] = [plot.clientWidth, plot.clientHeight];
    if (!w || h < 60) { plot.replaceChildren(); return; }
    const { from_s, to_s, link, statistic, summary: run, traced } = store.state;
    const width = w - EDGE.left - EDGE.right;
    const span = Math.max(to_s - from_s, store.step_s);
    x = (t) => EDGE.left + ((t - from_s) / span) * width;
    back = (p) => from_s + ((p - EDGE.left) / width) * span;
    const whole = Math.max(store.last_s - store.first_s, store.step_s);
    const overview = (t: number): number => EDGE.left + ((t - store.first_s) / whole) * width;
    const picture = svg("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": "Margin and received power against time; the values at the cursor are in the live text" });
    const hatch = (id: string, d: string, size: number): SVGElement =>
      svg("pattern", { id, width: size, height: size, patternUnits: "userSpaceOnUse" }, svg("path", { d }));
    picture.append(svg("defs", {}, hatch("outage-hatch", "M0 0L8 8M8 0L0 8", 8), hatch("flag-hatch", "M0 8L8 0", 8), hatch("marginal-dots", "M1 1h1.5v1.5h-1.5z", 4),
      svg("clipPath", { id: "lanes" }, svg("rect", { x: EDGE.left, y: 0, width, height: h }))));
    const text = (tx: number, ty: number, content: string, anchor = "start", kind = ""): SVGElement => svg("text", { x: px(tx), y: px(ty), "text-anchor": anchor, class: kind || null }, content);

    // Overview ribbon: the whole run, in the states the core found at every step.
    const ribbon = svg("g", { class: "ribbon" });
    for (const s of run?.states ?? []) ribbon.append(svg("rect", { class: `state-fill ${s.state}`, "data-state": s.state, x: px(overview(Math.max(store.first_s, s.start_s))), y: 2, height: 12, width: Math.max(0.5, px(overview(Math.min(store.last_s, s.end_s)) - overview(Math.max(store.first_s, s.start_s)))) }));
    const [wa, wb] = [overview(from_s), overview(to_s)];
    ribbon.append(svg("rect", { class: "window", x: px(wa), y: 1, width: px(Math.max(2, wb - wa)), height: 14 }));
    ribbon.addEventListener("pointerdown", (e) => {
      const at = (p: PointerEvent): number => store.first_s + ((p.clientX - plot.getBoundingClientRect().left - EDGE.left) / width) * whole;
      const start = at(e as PointerEvent);
      const pixel = (e as PointerEvent).clientX - plot.getBoundingClientRect().left;
      const part = Math.abs(pixel - wa) < 6 ? "from" : Math.abs(pixel - wb) < 6 ? "to" : "both";
      const move = (p: PointerEvent): void => {
        const shift = at(p) - start;
        store.zoom(from_s + (part === "to" ? 0 : shift), to_s + (part === "from" ? 0 : shift));
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", () => window.removeEventListener("pointermove", move), { once: true });
      e.preventDefault();
      e.stopPropagation();
    });

    // Flags lane.
    const mine = store.flags.filter((f) => f.link_id === link);
    const shown = mine.filter((f) => f.end_s > from_s && f.start_s < to_s);
    const rows = pack(shown.map((f) => ({ start_s: f.start_s, end_s: Math.max(f.end_s, f.start_s + (34 / width) * span) })));
    const flagRows = Math.min(4, Math.max(0, ...rows.map((r) => r + 1)));
    const top = 20 + flagRows * 13 + 4;
    const bottom = h - 18;
    const room = bottom - top;
    const lane = tracedParts(store).lane ? terms.get(link, statistic, traced!) : null;
    const extra = lane?.columns ? room * 0.25 : 0;
    const gap = 6;
    const powerHeight = room * 0.38 - gap;
    const marginHeight = room - powerHeight - gap - (extra ? extra + gap : 0);

    const suffix = statistic === "worst" ? "min" : "max";
    const columns = series?.columns ?? {};
    const stored = series?.level === null;
    const predicted = (name: string, unit: string): Band | null => stored
      ? band(columns, `${name}_${suffix}_${unit}`, `${name}_${suffix}_${unit}`)
      : band(columns, `${name}_${suffix}_low_${unit}`, `${name}_${suffix}_high_${unit}`, columns.missing_steps);
    const snr = store.link().measured?.quantity === "snr";
    const [second, secondUnit, secondKey] = snr ? ["snr", "db", "SNR"] : ["rx_power", "dbm", "Received power"];
    const measuredColumns = series?.measured ? { ...(stored ? { time_s: columns.time_s! } : { time_first_s: columns.time_first_s!, time_last_s: columns.time_last_s! }), ...series.measured } : null;
    const measured = measuredColumns && (stored
      ? band(measuredColumns, `measured_${second}_min_${secondUnit}`, `measured_${second}_max_${secondUnit}`)
      : band(measuredColumns, `measured_${second}_min_low_${secondUnit}`, `measured_${second}_max_high_${secondUnit}`));
    const limits = (bands: (Band | null)[], include: number[]): [number, number] => {
      let [low, high] = [Math.min(...include, Infinity), Math.max(...include, -Infinity)];
      for (const b of bands) for (let i = 0; i < (b?.low.length ?? 0); i += 1) {
        if (Number.isFinite(b!.low[i]!)) low = Math.min(low, b!.low[i]!);
        if (Number.isFinite(b!.high[i]!)) high = Math.max(high, b!.high[i]!);
      }
      if (!(low <= high)) return [-1, 1];
      const pad = Math.max(0.5, (high - low) * 0.08);
      return [low - pad, high + pad];
    };
    lanes = [];
    const addLane = (name: string, unit: string, row: string, at: number, tall: number, bands: [string, Band | null][], include: number[]): void => {
      const [low, high] = limits(bands.map((b) => b[1]), include);
      const y = (v: number): number => at + (1 - Math.min(1, Math.max(0, (v - low) / (high - low)))) * tall;
      const kept = bands.filter((b): b is [string, Band] => b[1] !== null);
      lanes.push({ name, unit, top: at, height: tall, y, row, bands: kept });
      const marks = ticks(low, high, Math.max(2, Math.floor(tall / 26)));
      for (const v of marks) picture.append(svg("path", { class: "grid", d: `M${EDGE.left} ${px(y(v))}H${EDGE.left + width}` }), text(EDGE.left - 5, y(v) + 4, tick(v, (marks[1] ?? v + 1) - marks[0]!), "end", "num"));
      if (bands.every((b) => b[1] === null) && !problem) picture.append(text(EDGE.left + 8, at + tall / 2, series ? "Not stored in this run" : "Loading"));
    };
    const marginal = run?.marginal_margin_db ?? 3;
    addLane("Link margin", "dB", "margin", top, marginHeight, [["predicted", predicted("margin", "db")]], [0, marginal]);
    if (extra && lane?.columns) {
      const c = lane.columns;
      const label = store.state.display?.rows.find((r) => r.key === traced)?.label ?? traced!;
      addLane(`Traced: ${label}`, lane.unit, traced!, top + marginHeight + gap, extra, [["traced", band({ time_first_s: c.time_first_s, time_last_s: c.time_last_s, low: c.low, high: c.high }, "low", "high", c.missing_steps)]], []);
    }
    addLane(secondKey!, snr ? "dB" : "dBm", second!, bottom - powerHeight, powerHeight, [["predicted", predicted(second!, secondUnit!)], ["measured", measured || null]], []);

    const clipped = svg("g", { "clip-path": "url(#lanes)" });
    for (const o of run?.outages ?? [])
      if (o.end_s > from_s && o.start_s < to_s)
        clipped.append(svg("rect", { class: "outage", x: px(x(o.start_s)), y: px(top), width: Math.max(1.5, px(x(o.end_s) - x(o.start_s))), height: px(room), "data-start": o.start_s, "data-end": o.end_s }));
    shown.forEach((f, i) => clipped.append(flagMark(f, Math.min(3, rows[i]!), top, marginHeight)));
    const base = lanes[0]!;
    clipped.append(svg("path", { class: "threshold", d: `M${EDGE.left} ${px(base.y(0))}H${EDGE.left + width}` }), svg("path", { class: "marginal", d: `M${EDGE.left} ${px(base.y(marginal))}H${EDGE.left + width}` }));
    for (const l of lanes) {
      for (const [kind, b] of l.bands) {
        let d = "";
        let pen = false;
        for (let i = 0; i < b.low.length; i += 1) {
          if (Number.isNaN(b.low[i]!)) { pen = false; continue; }
          const at = px(x((b.from[i]! + b.to[i]!) / 2));
          const [low, high] = [px(l.y(b.low[i]!)), px(l.y(b.high[i]!))];
          if (kind === "measured") d += `M${at} ${low}h0M${at} ${high}h0`;
          else if (b.gap[i]) { d += `M${at} ${low}V${high}h0.5`; pen = false; } // part of the bin is missing: not joined
          else { d += `${pen ? "L" : "M"}${at} ${low}L${at} ${high}`; pen = true; }
        }
        clipped.append(svg("path", { class: `series ${kind}`, d, "data-lane": l.row }));
      }
    }
    const tracedRow = tracedParts(store).emphasise ? traced : null;
    cursor = svg("g", { class: "cursor" });
    picture.append(clipped, ribbon, text(EDGE.left + 6, top + 12, "Link margin (dB)"),
      text(EDGE.left + width - 4, base.y(0) + 12, `Threshold ${db(0)} dB`, "end", "line-label"), text(EDGE.left + width - 4, base.y(marginal) - 4, `Marginal ${db(marginal)} dB`, "end", "line-label"));
    for (const l of lanes.slice(1)) picture.append(text(EDGE.left + 6, l.top + 12, `${l.name} (${l.unit})`));
    for (const l of lanes) if (l.row === tracedRow || (l.row === "margin" && tracedRow === "margin")) picture.append(svg("rect", { class: "trace-mark", x: EDGE.left, y: px(l.top), width: px(width), height: px(l.height) }));
    const last = lanes.at(-1)!;
    const legendX = EDGE.left + 150;
    const source = store.link().measured;
    picture.append(svg("path", { class: "series predicted", d: `M${legendX} ${last.top + 8}h20` }), text(legendX + 25, last.top + 12, "Predicted"),
      svg("path", { class: "series measured", d: `M${legendX + 92} ${last.top + 8}h0M${legendX + 98} ${last.top + 8}h0M${legendX + 104} ${last.top + 8}h0` }),
      text(legendX + 110, last.top + 12, source ? `Measured (${source.path.split(/[\\/]/).at(-1)})` : "Measured (none loaded)"));
    if (problem) picture.append(text(EDGE.left + 8, top + room / 2, problem));
    const step = span > 1500 * 2 ? [300, 600, 1800, 3600, 7200].find((s) => span / s <= width / 60) ?? 14400 : [1, 2, 5, 10, 30, 60, 300].find((s) => span / s <= width / 70) ?? 600;
    for (let t = Math.ceil(from_s / step) * step; t <= to_s; t += step) {
      const label = clock(t);
      const end = x(t) > w - 30;
      picture.append(text(end ? w - 2 : x(t), h - 4, step >= 60 ? label.replace(/:\d\d$/, "") : label, end ? "end" : "middle", "num"));
    }
    picture.append(cursor);
    plot.replaceChildren(picture);
    moveCursor();
  };

  const flagMark = (f: Flag, row: number, top: number, tall: number): SVGElement => {
    const [a, b] = [px(Math.max(x(f.start_s), EDGE.left)), px(x(f.end_s))];
    const y = 20 + row * 13;
    const mark = svg("g", { class: "flag-mark", "data-flag": f.id },
      svg("rect", { class: "flag-span", x: a, y: px(top), width: Math.max(1, b - a), height: px(tall) }),
      svg("path", { class: "flag-bracket", d: `M${a} ${px(top)}V${y + 6}H${b}V${px(top)}` }),
      svg("path", { class: "flag-diamond", d: `M${a + 4} ${y + 1}l5 5l-5 5l-5 -5z` }), svg("text", { x: a + 12, y: y + 10, class: "id flag-id" }, f.id), svg("title", {}, `${f.id} ${f.text}`));
    mark.addEventListener("pointerdown", (e) => {
      if ((e.target as Element).classList.contains("flag-span")) return; // the lane itself moves the cursor
      e.stopPropagation();
      store.set({ playing: false, selected: f.term, traced: f.term });
      store.go(f.start_s + store.step_s / 2);
    });
    return mark;
  };

  const moveCursor = (): void => {
    if (!cursor) return;
    const { time_s, display, from_s, to_s } = store.state;
    const h = plot.clientHeight;
    const width = plot.clientWidth - EDGE.left - EDGE.right;
    const overview = px(EDGE.left + ((time_s - store.first_s) / Math.max(store.last_s - store.first_s, store.step_s)) * width);
    const parts = [svg("path", { class: "cursor-line", d: `M${overview} 1V15` }), svg("path", { class: "cursor-notch", d: `M${overview - 4} 0h8l-4 5z` })];
    if (time_s >= from_s && time_s <= to_s) {
      const at = px(x(time_s));
      parts.push(svg("path", { class: "cursor-line", d: `M${at} 18V${h - 16}` }));
      for (const l of lanes) {
        const row = display?.rows.find((r) => r.key === l.row);
        const value = number(row?.value);
        if (!row || Number.isNaN(value)) continue;
        const right = at > plot.clientWidth - 90;
        parts.push(svg("circle", { class: "cursor-ring", cx: at, cy: px(l.y(value)), r: 3.5 }), svg("text", { class: "num cursor-value", x: at + (right ? -7 : 7), y: px(Math.min(l.top + l.height - 2, l.y(value) + 14)), "text-anchor": right ? "end" : "start" }, `${db(row.value)} ${row.unit}`));
      }
    }
    cursor.replaceChildren(...parts);
  };
  const labels = (): void => {
    const { time_s, display, playing, speed, summary: run } = store.state;
    const shown = playing ? time_s : display?.step_time_s ?? time_s;
    const fine = store.step_s < 1;
    when.textContent = elapsed(shown, fine);
    whenUtc.textContent = `${display ? utc(display.step_time_utc) : ""} of ${clock(store.last_s, fine)}`;
    const name = playing ? "Pause" : "Play";
    if (play.title !== name) { play.title = name; play.setAttribute("aria-label", name); play.replaceChildren(icon(playing ? "M3 2h3v10H3zM8 2h3v10H8z" : "M3 1l9 6-9 6z")); }
    speeds.forEach((b, i) => b.setAttribute("aria-pressed", String(SPEEDS[i] === speed)));
    if (run) summary.textContent = `Outage ${duration(run.outage_s)} · No data ${duration(run.no_data_s)} · Availability ${percent(run.availability_percent)} of steps with a result · Lowest margin ${db(run.lowest_margin_db)} dB · ${store.activeFlags().length} flags at cursor · ${store.flags.length} in run`;
    if (!playing && display) {
      const value = (key: string): string => { const r = display.rows.find((q) => q.key === key); return r ? `${r.label} ${db(r.value)} ${r.unit}` : ""; };
      live.textContent = `${elapsed(display.step_time_s, fine)}: ${value("margin")}, ${value("rx_power")}, ${display.state.replace("_", " ")}`;
    }
  };

  const local = (e: MouseEvent): number => e.clientX - plot.getBoundingClientRect().left;
  plot.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    store.set({ playing: false });
    store.go(back(local(e)));
    const move = (p: PointerEvent): void => store.go(back(local(p)));
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", () => window.removeEventListener("pointermove", move), { once: true });
  });
  plot.addEventListener("wheel", (e) => {
    e.preventDefault();
    const { from_s, to_s } = store.state;
    const span = to_s - from_s;
    if (e.shiftKey) { const by = Math.sign(e.deltaY || e.deltaX) * span * 0.1; store.zoom(from_s + by, to_s + by); return; }
    const factor = e.deltaY > 0 ? 1.25 : 0.8;
    const at = Math.min(to_s, Math.max(from_s, back(local(e))));
    store.zoom(at - (at - from_s) * factor, at + (to_s - at) * factor);
  }, { passive: false });
  const readout = el("div", { class: "readout", hidden: true });
  region.append(readout);
  plot.addEventListener("pointermove", (e) => {
    const t = back(local(e));
    const lines = [clock(t, store.step_s < 1)];
    for (const l of lanes) for (const [kind, b] of l.bands) {
      let best = -1;
      for (let i = 0; i < b.from.length; i += 1) if (b.from[i]! - store.step_s / 2 <= t && t < b.to[i]! + store.step_s / 2) { best = i; break; }
      if (best < 0) continue;
      const [low, high] = [b.low[best]!, b.high[best]!];
      lines.push(`${l.name}${kind === "measured" ? ", measured" : ""}: ${low === high ? db(low) : `${db(low)} to ${db(high)}`} ${l.unit}`);
    }
    readout.hidden = false;
    readout.replaceChildren(...lines.map((line) => el("div", { class: "num" }, line)));
    readout.style.left = `${Math.min(region.clientWidth - 240, local(e) + 14)}px`;
  });
  plot.addEventListener("pointerleave", () => { readout.hidden = true; });

  store.subscribe((state, changed) => {
    const any = (...keys: string[]): boolean => keys.some((k) => changed.has(k as "link"));
    if (any("link", "from_s", "to_s")) void load();
    if (any("link", "from_s", "to_s", "statistic", "traced", "summary")) draw();
    else if (any("time_s", "display")) moveCursor();
    if (any("from_s", "to_s")) zoom.value = state.from_s === store.first_s && state.to_s === store.last_s ? "fit" : zoom.value === "fit" ? "custom" : zoom.value;
    if (any("time_s", "display", "playing", "speed", "summary", "link")) labels();
  });
  new ResizeObserver(() => { void load(); draw(); }).observe(plot);
  terms.onReady(draw);
  labels();
}
