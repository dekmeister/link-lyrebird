import { Api, ApiError, readSettings, saveSettings } from "./api.ts";
import type { Display, Flag, Manifest, Platforms, Profile, RunEntry, Settings, Summary, Tiles } from "./api.ts";
import { button, el } from "./dom.ts";
import { count, db, fixed } from "./format.ts";
import { createGlobe } from "./globe.ts";
import { chip, inspector } from "./inspector.ts";
import { onlineSettings, worldTerrain } from "./online.ts";
import { Layout } from "./layout.ts";
import { linkTitle, scenarioPanel } from "./panels.ts";
import { profilePanel } from "./profile.ts";
import { SPEEDS, Store } from "./store.ts";
import { timeline } from "./timeline.ts";
import { TRACE, tracedParts } from "./trace.ts";

declare const __ONLINE__: boolean;
const page = document.documentElement;
const app = document.getElementById("app")!;

function theme(settings: Settings): HTMLElement {
  const dark = matchMedia("(prefers-color-scheme: dark)");
  let chosen = settings.theme ?? "dusk";
  const apply = (): void => { page.dataset.theme = chosen === "auto" ? (dark.matches ? "dusk" : "light") : chosen; };
  dark.addEventListener("change", apply);
  apply();
  const choose = el("select", { "aria-label": "Theme" }, ...[["dusk", "Dusk"], ["light", "Light"], ["auto", "Auto"]].map(([v, label]) => el("option", { value: v!, selected: v === chosen }, label!)));
  choose.addEventListener("change", () => { chosen = choose.value as typeof chosen; apply(); void saveSettings({ theme: chosen }); });
  return choose;
}

function startPage(settings: Settings, folder: string, runs: RunEntry[]): void {
  app.className = "start";
  app.replaceChildren(
    el("header", {}, el("h1", {}, "link-lyrebird"), theme(settings)),
    el("main", {}, el("h2", {}, "Open a run"), el("p", { class: "about" }, `Runs in ${folder}`),
      runs.length ? el("ul", { class: "runs" }, ...runs.map((r) => el("li", {}, el("a", { href: `?run=${encodeURIComponent(r.name)}` }, el("strong", {}, r.scenario), el("span", { class: "id" }, r.name), el("span", { class: "about" }, `Computed ${r.run_time_utc.slice(0, 19).replace("T", " ")} UTC · links ${r.links.join(", ")}`)))))
        : el("p", {}, "No run folders here. Compute one with lyrebird run, or open one with lyrebird view RUN.")));
  page.dataset.ready = "true";
}

function search(store: Store): HTMLElement {
  const input = el("input", { type: "search", placeholder: "Find a platform, link, flag or value", "aria-label": "Find a platform, link, flag or value", list: "found" });
  const list = el("datalist", { id: "found" });
  const actions = new Map<string, () => void>();
  const refresh = (): void => {
    actions.clear();
    for (const p of store.manifest.platforms) actions.set(p.id, () => document.querySelector<HTMLElement>(`[data-id="${CSS.escape(p.id)}"]`)?.focus());
    for (const l of store.manifest.links) actions.set(`Link ${l.id}`, () => store.set({ link: l.id }));
    for (const f of store.flags) actions.set(`${f.id} ${f.name.replaceAll("_", " ")}`, () => { store.set({ playing: false, link: f.link_id, selected: f.term }); store.go(f.start_s + store.step_s / 2); });
    for (const r of store.state.display?.rows ?? []) actions.set(r.label, () => store.set({ selected: r.key }));
    list.replaceChildren(...[...actions.keys()].map((value) => el("option", { value })));
  };
  input.addEventListener("focus", refresh);
  input.addEventListener("change", () => { actions.get(input.value)?.(); input.value = ""; });
  return el("div", { class: "search" }, input, list);
}

/** Asks the core about the step at the cursor: one request in flight, the newest wins. */
function follow(store: Store, api: Api, layout: Layout): void {
  let busy = false;
  let again = false;
  let asked = "";
  const key = (): string => { const s = store.state; return `${s.time_s} ${s.link} ${s.statistic}`; };
  const ask = async (): Promise<void> => {
    if (busy) { again = true; return; }
    busy = true;
    do {
      again = false;
      if (key() === asked) break;
      asked = key();
      const { time_s, link, statistic, playing } = store.state;
      const time = `${time_s} s`;
      const started = performance.now();
      try {
        const [display, platforms, profile] = await Promise.all([
          api.get<Display>("display", { link, time, statistic }), api.get<Platforms>("platforms", { time }),
          layout.isOpen("profile_open") ? api.get<Profile>("profile", { link, time }) : null,
        ]);
        // A newer link or statistic must not be shown with this reply.
        if (store.state.link === link && store.state.statistic === statistic) store.set({ display, platforms, profile, error: null });
      } catch (error) {
        store.set({ display: null, platforms: null, profile: null, error: `The core could not answer: ${error instanceof Error ? error.message : String(error)}` });
      }
      if (playing) await new Promise((done) => setTimeout(done, Math.max(0, 100 - (performance.now() - started))));
    } while (again || key() !== asked);
    busy = false;
  };
  const summarise = async (): Promise<void> => {
    const { link } = store.state;
    try {
      const summary = await api.get<Summary>("summary", { link });
      if (store.state.link === link) store.set({ summary });
    } catch (error) { store.set({ error: String(error) }); }
  };
  store.subscribe((_, changed) => {
    if (changed.has("link")) void summarise();
    if (["time_s", "link", "statistic", "playing"].some((k) => changed.has(k as "link"))) void ask();
  });
  app.addEventListener("layout", () => { if (layout.isOpen("profile_open") && !store.state.profile) { asked = ""; void ask(); } });
  void summarise();
  void ask();
}

function playback(store: Store): void {
  let last: number | null = null;
  const tick = (now: number): void => {
    const { playing, speed, time_s } = store.state;
    if (!playing) { last = null; return; }
    if (last !== null) {
      const next = store.clamp(time_s + ((now - last) / 1000) * speed);
      store.set({ time_s: next });
      if (next >= store.last_s) store.set({ playing: false });
    }
    last = now;
    requestAnimationFrame(tick);
  };
  store.subscribe((state, changed) => {
    if (!changed.has("playing")) return;
    if (state.playing) {
      if (state.time_s >= store.last_s) store.set({ time_s: store.first_s });
      requestAnimationFrame(tick);
    } else store.go(state.time_s); // numbers exist at steps only
  });
}

function keyboard(store: Store, layout: Layout): void {
  app.tabIndex = -1;
  app.addEventListener("keydown", (e) => {
    const target = e.target as HTMLElement;
    if (target.closest("input:not([type=checkbox]), textarea, select, [contenteditable]") || e.ctrlKey || e.altKey || e.metaKey) return;
    // Space and Enter belong to the focused button.
    if (e.key === " " && target.closest("button, input, a")) return;
    const { speed, selected, traced } = store.state;
    const faster = (by: number): void => store.set({ speed: SPEEDS[Math.min(SPEEDS.length - 1, Math.max(0, SPEEDS.indexOf(speed) + by))]! });
    const actions: Record<string, () => void> = {
      " ": () => store.set({ playing: !store.state.playing }),
      ArrowLeft: () => (e.shiftKey ? (store.set({ playing: false }), store.go(store.state.time_s - 10)) : store.stepBy(-1)),
      ArrowRight: () => (e.shiftKey ? (store.set({ playing: false }), store.go(store.state.time_s + 10)) : store.stepBy(1)),
      "[": () => faster(-1), "]": () => faster(1),
      j: () => store.jumpFlag(-1), k: () => store.jumpFlag(1),
      t: () => { if (selected && TRACE[selected]) store.set({ traced: traced === selected ? null : selected }); },
      Escape: () => store.set({ traced: null }),
      f: () => layout.togglePreset(), 1: () => layout.apply("analysis"), 2: () => layout.apply("globe"), 3: () => layout.apply("review"),
    };
    const action = actions[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    if (action) { e.preventDefault(); action(); }
  });
  // A click on the page keeps the keys working without taking the focus from a control.
  app.addEventListener("pointerdown", (e) => { if (!(e.target as Element).closest("button, input, select, a, [tabindex='0']")) app.focus({ preventScroll: true }); });
  app.focus({ preventScroll: true });
}

async function runPage(api: Api, settings: Settings): Promise<void> {
  const [manifest, { flags }, tiles] = await Promise.all([api.get<Manifest>("run"), api.get<{ flags: Flag[] }>("flags"), api.get<Tiles>("tiles")]);
  const store = new Store(manifest, flags);
  document.title = `${manifest.scenario.name} · link-lyrebird`;
  app.replaceChildren();
  const layout = new Layout(app, settings);
  const { regions } = layout;
  const title = el("span", { class: "id about title" });
  regions.top.append(api.run === null ? el("h1", {}, "link-lyrebird") : el("h1", {}, el("a", { href: "." }, "link-lyrebird")), search(store), el("span", { class: "spacer" }), title, theme(settings), layout.controls);
  regions.rail.append(
    button("Scenario", () => { layout.toggle("scenario_open", true); regions.scenario.querySelector<HTMLElement>("[role=treeitem]")?.focus(); }, {}, "☰"),
    button("Flags", () => { layout.toggle("scenario_open", true); regions.scenario.querySelector<HTMLElement>(".inbox button")?.focus(); }, {}, "◇"));
  const traceText = el("span", {});
  const clear = button("Clear trace", () => store.set({ traced: null }));
  const barChip = el("span", { class: "bar-chip" });
  const host = el("div", { id: "globe" });
  regions.globe.append(el("div", { class: "trace-bar", role: "status" }, traceText, el("span", { class: "spacer" }), barChip, clear), host);
  scenarioPanel(store, layout);
  const terms = inspector(store, api, layout, settings);
  profilePanel(store, layout);
  timeline(store, api, layout, terms);

  const models = [...new Set(manifest.links.flatMap((l) => [l.propagation.primary, ...l.propagation.additional].map((m) => m.standard.split(/[,(]/)[0]!.trim())))];
  const onlineFact = el("span", { class: `fact ${__ONLINE__ ? "online" : ""}` }, !__ONLINE__ ? "Offline" : settings.ion_token ? "Online build" : "Online build, no token: services off");
  const indicator = el("div", { class: "online-indicator", role: "status", hidden: true }, "Online map data: this is not the terrain the analysis used");
  if (__ONLINE__) { regions.globe.append(indicator); regions.rail.append(onlineSettings(settings)); }
  const status = el("span", { role: "status" });
  const right = el("span", { class: "status-flags" });
  const fact = (text: string, kind = ""): HTMLElement => el("span", { class: `fact ${kind}` }, text);
  regions.status.append(status, fact(`Computed ${manifest.run_time_utc.slice(0, 16).replace("T", " ")} UTC`), fact(`${count(manifest.timeline.analysis_steps)} steps × ${manifest.links.length} links`), fact(models.join(" · ")),
    ...(manifest.terrain ? [fact(`DEM ${manifest.terrain.dem.kind} · k = ${fixed(manifest.terrain.k_factor, 2)}`)] : [fact("No terrain in this run")]),
    ...(tiles.same_dem === false ? [fact("The displayed terrain is not the DEM the run used", "warning")] : []),
    ...(tiles.tiles ? [] : [fact("No map tiles")]), onlineFact, el("span", { class: "spacer" }), right);

  const refresh = (): void => {
    const { traced, display, error } = store.state;
    const row = display?.rows.find((r) => r.key === traced);
    const parts = tracedParts(store);
    title.textContent = linkTitle(store);
    const views = [parts.globe.length ? "globe" : "", parts.profile.length ? "path profile" : "", parts.lane || parts.emphasise ? "timeline" : ""].filter(Boolean);
    traceText.replaceChildren(...(traced ? ["Tracing ", el("strong", {}, `${row?.label ?? traced} ${db(row?.value)} ${row?.unit ?? ""}`), ` · highlighted on ${views.join(", ") || "the budget only"}`] : ["Select a budget row and press T to trace it"]));
    clear.hidden = traced === null;
    barChip.replaceChildren(...(layout.isOpen("inspector_open") ? [] : [chip(store), el("span", {}, `◇ ${store.activeFlags().length} flags`)]));
    status.textContent = error ?? (display ? "Ready" : "Loading");
    right.textContent = store.activeFlags().map((f) => `◇ ${f.id} ${f.name.replaceAll("_", " ")}`).join(" · ");
  };
  store.subscribe((_, changed) => { if (["traced", "display", "link", "error"].some((k) => changed.has(k as "link"))) refresh(); });
  app.addEventListener("layout", refresh);
  refresh();
  playback(store);
  keyboard(store, layout);
  follow(store, api, layout);
  const handle: Record<string, unknown> = { store }; // for the tests
  Object.assign(window, { lyrebird: handle });
  page.dataset.ready = "true";
  try {
    const globe = await createGlobe(store, api, host, tiles.tiles, __ONLINE__ && settings.ion_token ? async () => {
      // A refused token or a blocked host must not take the globe away.
      try { return await worldTerrain(settings.ion_token!); } catch (error) { onlineFact.textContent = `Online terrain did not load: ${error instanceof Error ? error.message : String(error)}`; return null; }
    } : null, (on) => {
      if (__ONLINE__) indicator.hidden = !on;
    });
    handle.globe = globe.widget;
    // Tests and the status bar read this: "ready" once every tile in view is drawn.
    const { scene } = globe.widget;
    const loaded = (): void => { page.dataset.globe = scene.globe.tilesLoaded ? "ready" : "loading"; };
    scene.postRender.addEventListener(loaded);
    scene.globe.tileLoadProgressEvent.addEventListener(loaded);
  } catch (error) {
    page.dataset.globe = "failed";
    host.replaceChildren(el("p", { class: "empty", role: "alert" }, `The globe cannot be drawn: ${error instanceof Error ? error.message : String(error)}. The other panels still work.`));
  }
}

try {
  const settings = await readSettings();
  const run = new URLSearchParams(location.search).get("run");
  if (run !== null) await runPage(new Api(run), settings);
  else {
    const { folder, runs } = await new Api(null).get<{ folder: string; runs: RunEntry[] | null }>("runs");
    if (runs) startPage(settings, folder, runs);
    else await runPage(new Api(null), settings);
  }
} catch (error) {
  app.replaceChildren(el("main", { class: "empty", role: "alert" }, el("h1", {}, "The run cannot be opened"), el("p", {}, error instanceof ApiError || error instanceof Error ? error.message : String(error))));
  page.dataset.ready = "failed";
}
