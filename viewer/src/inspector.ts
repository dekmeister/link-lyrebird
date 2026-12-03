// The link budget at the cursor (docs/ui/UI-SPEC.md section 5.5) and the antenna view.
import type { Api, BudgetRow, Settings, Term } from "./api.ts";
import { antennaView } from "./antenna.ts";
import { badge, button, el, glyph, number, px, STATE_WORD, svg } from "./dom.ts";
import { db, km, seconds, signedDb } from "./format.ts";
import type { Layout } from "./layout.ts";
import type { Store } from "./store.ts";
import { rowFlags, TRACE } from "./trace.ts";

const SPARK = { width: 90, height: 18 };
const FLAT_DB = 0.05;

/** Each budget row over the whole run, asked for once per link and statistic. */
export class Terms {
  private readonly api: Api;
  private readonly cache = new Map<string, Term | null>();
  private readonly listeners: (() => void)[] = [];
  constructor(api: Api) { this.api = api; }
  onReady(listener: () => void): void { this.listeners.push(listener); }

  get(link: string, statistic: string, key: string): Term | null {
    const id = `${link}\n${statistic}\n${key}`;
    const held = this.cache.get(id);
    if (held !== undefined) return held;
    this.cache.set(id, null);
    if (TRACE[key])
      this.api.get<Term>("term", { link, statistic, key, max_points: 4000 }).then(
        (term) => { this.cache.set(id, term); for (const listener of this.listeners) listener(); },
        () => { /* the row then shows no trend, with the reason in its tooltip */ },
      );
    return null;
  }
}

export function budgetText(row: BudgetRow): string { return `${row.label}\t${db(row.value)}\t${row.unit}`; }

export function chip(store: Store): HTMLElement {
  const { display } = store.state;
  const state = display?.state ?? "no_data";
  const margin = display?.rows.find((r) => r.key === "margin");
  const worst = display?.statistic === "worst" ? margin?.value : undefined;
  return el("span", { class: `chip ${state}`, title: "State of the worst margin in the step" },
    glyph(state), el("span", {}, STATE_WORD[state]), worst === undefined ? null : el("span", { class: "num" }, signedDb(worst)));
}

export function inspector(store: Store, api: Api, layout: Layout, settings: Settings): Terms {
  const minutes = settings.trend_minutes ?? 15;
  const region = layout.regions.inspector;
  const terms = new Terms(api);
  const choose = el("select", { "aria-label": "Link" }, ...store.manifest.links.map((l) => el("option", { value: l.id }, l.id)));
  choose.addEventListener("change", () => store.set({ link: choose.value }));
  const about = el("span", { class: "id about" });
  const state = el("span", {});
  const statistics = el("div", { class: "segmented", role: "group", "aria-label": "Sample of the step" });
  const buttons = (["worst", "best"] as const).map((s) => {
    const one = button(s === "worst" ? "Worst" : "Best", () => store.set({ statistic: s }));
    statistics.append(one);
    return [s, one] as const;
  });
  const body = el("tbody", {});
  const table = el("table", { class: "budget", "aria-label": "Link budget" },
    el("colgroup", {}, ...["", "c-spark", "c-value", "c-unit", "c-level", "c-flags"].map((c) => el("col", { class: c || null }))),
    el("thead", {}, el("tr", {}, ...["Parameter", `±${minutes} min`, "Value", "Unit", "Level (dBm)", "Flags"].map((h, i) => el("th", { scope: "col", class: i === 2 || i === 4 ? "num" : null }, h)))), body);
  const mean = el("div", { class: "mean" });
  const note = el("p", { class: "note" });
  const tabs = el("div", { class: "segmented", role: "tablist", "aria-label": "Inspector" });
  const budgetPane = el("div", { role: "tabpanel", class: "pane", id: "pane-budget", "aria-labelledby": "tab-budget", tabindex: 0 }, table, mean, note);
  const antennaPane = el("div", { role: "tabpanel", class: "pane", id: "pane-antenna", "aria-labelledby": "tab-antenna", tabindex: 0, hidden: true });
  const panes: [string, string, HTMLElement][] = [["budget", "Link budget", budgetPane], ["antenna", "Antenna view", antennaPane]];
  const tabButtons = panes.map(([name, label], i) => {
    const one = button(label, () => show(name), { role: "tab", id: `tab-${name}`, "aria-controls": `pane-${name}`, "aria-selected": i === 0, tabindex: i === 0 ? 0 : -1 });
    one.setAttribute("aria-selected", String(i === 0));
    one.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.stopPropagation();
      e.preventDefault();
      const other = panes[1 - i]![0];
      show(other);
      document.getElementById(`tab-${other}`)?.focus();
    });
    tabs.append(one);
    return one;
  });
  const antenna = antennaView(antennaPane, store, api);
  const show = (name: string): void => {
    panes.forEach(([n, , pane], i) => {
      pane.hidden = n !== name;
      tabButtons[i]!.setAttribute("aria-selected", String(n === name));
      tabButtons[i]!.tabIndex = n === name ? 0 : -1;
    });
    antenna.render();
  };
  region.append(
    el("div", { class: "panel-header" }, el("h2", {}, "Link inspector"), el("span", { class: "spacer" }), el("span", { class: "about" }, "Losses shown as negative"), layout.collapse("inspector_open", "link inspector")),
    el("div", { class: "link-bar" }, choose, about, el("span", { class: "spacer" }), state),
    el("div", { class: "link-bar" }, tabs, el("span", { class: "spacer" }), statistics), antennaPane, budgetPane);

  const collapsed = new Set<string>();
  let popover: HTMLElement | null = null;
  const closePopover = (): boolean => {
    const was = popover !== null;
    popover?.remove();
    popover = null;
    return was;
  };
  const provenance = (row: BudgetRow, at: HTMLElement): void => {
    closePopover();
    const text = budgetText(row);
    const close = button("Close", () => { closePopover(); at.focus(); });
    const list = el("dl", {}, el("dt", {}, "Stored column"), el("dd", { class: "id" }, row.source));
    if (row.formula) list.append(el("dt", {}, "Formula"), el("dd", { class: "id" }, row.formula));
    const display = store.state.display;
    if (display) list.append(el("dt", {}, "Run and step"), el("dd", { class: "id" }, `${display.run_id} step ${display.step}`));
    const models = store.link().propagation;
    if (["basic_loss", "free_space_loss", "model_excess", "additive_loss"].includes(row.key))
      list.append(el("dt", {}, "Models"), el("dd", {}, [models.primary, ...models.additional].map((m) => m.standard).join("; ")));
    const copied = el("span", { role: "status" });
    const copy = button("Copy row as text", () => {
      navigator.clipboard.writeText(text).then(() => { copied.textContent = "Copied"; }, () => { copied.textContent = "The browser refused the clipboard"; });
    });
    popover = el("div", { class: "popover", role: "dialog", "aria-label": `Where ${row.label} comes from` }, el("h3", {}, row.label), list, copy, close, copied);
    popover.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); closePopover(); at.focus(); } });
    region.append(popover);
    close.focus();
  };

  const spark = (row: BudgetRow): { node: SVGElement | null; title: string } => {
    const { link, statistic, display } = store.state;
    const term = terms.get(link, statistic, row.key);
    if (!term) return { node: null, title: TRACE[row.key] ? "" : "One value for the whole run" };
    if (!term.columns) return { node: null, title: `Trend ${term.why_missing ?? "missing"}` };
    const { width, height } = SPARK;
    const now = display?.step_time_s ?? store.state.time_s;
    const from = now - minutes * 60;
    const span = minutes * 120;
    const c = term.columns;
    const points: { x: number; low: number; high: number; gap: boolean }[] = [];
    let least = Infinity;
    let most = -Infinity;
    for (let i = 0; i < c.low.length; i += 1) {
      const x = ((c.time_first_s[i]! + c.time_last_s[i]!) / 2 - from) / span;
      if (c.time_last_s[i]! < from || c.time_first_s[i]! > from + span) continue;
      const [low, high] = [number(c.low[i]), number(c.high[i])];
      points.push({ x: x * width, low, high, gap: Number.isNaN(low) || (c.missing_steps[i] ?? 0) > 0 });
      if (Number.isFinite(low)) least = Math.min(least, low);
      if (Number.isFinite(high)) most = Math.max(most, high);
    }
    const flat = !(most - least >= FLAT_DB);
    const y = (v: number): number => flat ? height / 2 : height - 2 - Math.min(1, Math.max(0, (v - least) / (most - least))) * (height - 4);
    let d = "";
    let pen = false;
    for (const p of points) {
      if (Number.isNaN(p.low)) { pen = false; continue; }
      d += `${pen ? "L" : "M"}${px(p.x)} ${px(y(p.low))}L${px(p.x)} ${px(y(p.high))}`;
      pen = !p.gap;
    }
    const node = svg("svg", { class: "spark", width, height, viewBox: `0 0 ${width} ${height}`, "aria-hidden": "true" });
    for (const f of store.flags)
      if (f.link_id === link && f.term === row.key && f.end_s > from && f.start_s < from + span) {
        const x = Math.max(0, ((f.start_s - from) / span) * width);
        node.append(svg("rect", { class: "tint", x, y: 0, height, width: Math.max(1, Math.min(width, ((f.end_s - from) / span) * width) - x) }));
      }
    node.append(svg("path", { d: `M${width / 2} 0V${height}`, class: "now" }), svg("path", { d, class: flat ? "flat" : "line" }));
    const here = number(row.value);
    if (Number.isFinite(here)) node.append(svg("circle", { cx: width / 2, cy: Math.min(height - 2, Math.max(2, y(here))), r: 2 }));
    const range = least <= most ? `${db(least)} to ${db(most)} ${row.unit} over ±${minutes} min` : "no value in the window";
    return { node, title: range };
  };

  const trace = (key: string): void => { if (TRACE[key]) store.set({ selected: key, traced: store.state.traced === key ? null : key }); };
  const render = (): void => {
    const { display, platforms, link, selected, traced, statistic } = store.state;
    choose.value = link;
    const look = platforms?.looks[link]?.from_tx;
    about.textContent = `${store.link().tx} → ${store.link().rx} · ${km(look?.range_m)}`;
    about.title = "Straight-line range at the step's centre";
    state.replaceChildren(chip(store));
    for (const [s, one] of buttons) one.setAttribute("aria-pressed", String(s === statistic));
    if (!display) {
      body.replaceChildren(el("tr", {}, el("td", { colspan: 6, class: "skeleton" }, store.state.error ?? "Loading the budget")));
      return;
    }
    const focused = (document.activeElement as HTMLElement | null)?.closest<HTMLElement>("tr[data-key]")?.dataset.key;
    const parents = new Set(display.rows.map((r) => r.parent));
    const rows = display.rows.filter((r) => r.parent === null || !collapsed.has(r.parent)).map((row) => {
      const flags = rowFlags(store, row.key);
      const line = spark(row);
      const label = el("td", { class: row.kind === "component" ? "label child" : "label" });
      if (parents.has(row.key)) {
        const shut = collapsed.has(row.key);
        label.append(button(`${shut ? "Show" : "Hide"} the parts of ${row.label}`, () => {
          if (!collapsed.delete(row.key)) collapsed.add(row.key);
          render();
        }, { class: "plain disclose", "aria-expanded": shut ? "false" : "true" }, svg("svg", { viewBox: "0 0 10 10", width: 10, height: 10, class: "icon", "aria-hidden": "true" }, svg("path", { d: shut ? "M3 1l4 4-4 4" : "M1 3l4 4 4-4" }))));
      }
      label.append(el("span", {}, row.label));
      const why = row.value === null ? "No value: see the flags at this step" : `${row.source}${row.formula ? ` = ${row.formula}` : ""}`;
      const value = el("td", { class: `num value${flags.length ? " flagged" : ""}`, title: why });
      if (row.key === "margin") value.append(glyph(display.state));
      value.append(el("span", { class: "figure" }, db(row.value)));
      const level = el("td", { class: "num level" });
      if (row.kind === "contribution") {
        if (row.level_label) level.append(el("span", { class: "small" }, `${row.level_label} `));
        level.append(db(row.level_dbm));
      }
      const node = el("tr", { "data-key": row.key, class: `${row.kind}${selected === row.key ? " selected" : ""}${traced === row.key ? " traced" : ""}`, tabindex: (selected ?? "tx_power") === row.key ? 0 : -1, "aria-selected": null },
        label, el("td", { title: line.title }, line.node), value, el("td", { class: "unit" }, row.unit), level, el("td", {}, ...flags.map((f) => badge(f.id, f.text))));
      node.addEventListener("click", (e) => { if (!(e.target as Element).closest("button")) { store.set({ selected: row.key }); focusRow(row.key); } });
      node.addEventListener("dblclick", () => trace(row.key));
      node.addEventListener("contextmenu", (e) => { e.preventDefault(); provenance(row, node); });
      return node;
    });
    body.replaceChildren(...rows);
    if (focused) focusRow(focused);
    mean.replaceChildren(el("span", { class: "about" }, "Mean over the step"), ...display.mean.map((m) => el("span", {}, `${m.label} `, el("span", { class: "num" }, db(m.value)), ` ${m.unit}`)));
    const when = seconds(display.sample_time_s);
    note.textContent = `${statistic === "worst" ? "Worst" : "Best"} of ${display.samples} samples in the step, at ${when} from the epoch. The state uses the worst.`;
  };
  const focusRow = (key: string): void => body.querySelector<HTMLElement>(`tr[data-key="${key}"]`)?.focus({ preventScroll: true });
  body.addEventListener("keydown", (e) => {
    const row = (e.target as Element).closest<HTMLElement>("tr[data-key]");
    if (!row || e.target !== row) return;
    const list = [...body.querySelectorAll<HTMLElement>("tr[data-key]")];
    const next = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (next) {
      const to = list[list.indexOf(row) + next];
      if (to) { store.set({ selected: to.dataset.key! }); focusRow(to.dataset.key!); }
    } else if (e.key === "Enter") trace(row.dataset.key!);
    else if (e.key === "i") provenance(store.state.display!.rows.find((r) => r.key === row.dataset.key)!, row);
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  terms.onReady(() => render());
  store.subscribe((_, changed) => {
    if (changed.has("link") || changed.has("statistic")) closePopover();
    if (["display", "platforms", "selected", "traced", "link", "statistic", "error"].some((k) => changed.has(k as "link"))) render();
  });
  render();
  return terms;
}
