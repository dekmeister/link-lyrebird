// The frame: regions, splitters, presets, collapsing (docs/ui/UI-SPEC.md section 3).
import type { Settings } from "./api.ts";
import { saveSettings } from "./api.ts";
import { button, el, svg } from "./dom.ts";

type SizeKey = "scenario_width_px" | "inspector_width_px" | "profile_width_px" | "bottom_height_px";
type OpenKey = "scenario_open" | "inspector_open" | "profile_open" | "timeline_open";
const SIZES: Record<SizeKey, { initial: number; least: number; most: number; variable: string }> = {
  scenario_width_px: { initial: 250, least: 200, most: 800, variable: "--w-scenario" },
  inspector_width_px: { initial: 610, least: 480, most: 2000, variable: "--w-inspector" },
  profile_width_px: { initial: 560, least: 360, most: 2000, variable: "--w-profile" },
  bottom_height_px: { initial: 262, least: 150, most: 1000, variable: "--h-bottom" },
};
const GLOBE_LEAST = { width: 480, height: 320 };
const PANELS: [OpenKey, string, string][] = [
  ["scenario_open", "Scenario and flags", "M1 2h12v10H1zM5 2v10"],
  ["inspector_open", "Link inspector", "M1 2h12v10H1zM9 2v10"],
  ["profile_open", "Path profile", "M1 2h12v10H1zM1 8h6v4"],
  ["timeline_open", "Timeline", "M1 2h12v10H1zM1 8h12"],
];
export type Preset = "analysis" | "globe" | "review";
const PRESETS: [Preset, string][] = [["analysis", "Analysis"], ["globe", "Globe + timeline"], ["review", "Review"]];

export class Layout {
  readonly regions: Record<"top" | "rail" | "scenario" | "globe" | "inspector" | "profile" | "timeline" | "status", HTMLElement>;
  private readonly root: HTMLElement;
  private readonly sizes: Record<SizeKey, number>;
  private readonly open: Record<OpenKey, boolean>;
  private preset: Preset;
  private readonly presetButtons = new Map<Preset, HTMLButtonElement>();
  private readonly panelButtons = new Map<OpenKey, HTMLButtonElement>();
  readonly controls: HTMLElement;

  constructor(root: HTMLElement, settings: Settings) {
    this.root = root;
    root.classList.add("app");
    this.preset = (settings.preset as Preset | undefined) ?? "analysis";
    this.sizes = Object.fromEntries(
      Object.entries(SIZES).map(([k, s]) => [k, settings[k as SizeKey] ?? s.initial]),
    ) as Record<SizeKey, number>;
    this.open = Object.fromEntries(
      PANELS.map(([key]) => [key, settings[key] ?? true]),
    ) as Record<OpenKey, boolean>;
    const section = (tag: "header" | "nav" | "section" | "footer" | "main", name: string, label: string) =>
      el(tag, { class: `region ${name}`, "aria-label": label, "data-region": name });
    this.regions = {
      top: section("header", "top", "Application"), rail: section("nav", "rail", "Panels"),
      scenario: section("section", "scenario", "Scenario and flags"), globe: section("main", "globe-region", "Globe"),
      inspector: section("section", "inspector", "Link inspector"), profile: section("section", "profile", "Path profile"),
      timeline: section("section", "timeline", "Timeline"), status: section("footer", "status", "Status"),
    };
    root.append(
      this.regions.top, this.regions.rail, this.regions.scenario, this.splitter("scenario_width_px", "x", 1),
      this.regions.globe, this.splitter("inspector_width_px", "x", -1), this.regions.inspector,
      this.splitter("bottom_height_px", "y", -1), this.regions.profile,
      this.splitter("profile_width_px", "x", 1), this.regions.timeline, this.regions.status,
    );
    const presets = el("div", { class: "segmented", role: "group", "aria-label": "Layout" });
    for (const [name, label] of PRESETS) {
      const one = button(label, () => this.apply(name));
      this.presetButtons.set(name, one);
      presets.append(one);
    }
    const toggles = el("div", { class: "buttons", role: "group", "aria-label": "Show panels" });
    for (const [key, label, path] of PANELS) {
      const one = button(label, () => this.toggle(key), {}, svg("svg", { viewBox: "0 0 14 14", width: 14, height: 14, class: "icon", "aria-hidden": "true" }, svg("path", { d: path })));
      this.panelButtons.set(key, one);
      toggles.append(one);
    }
    this.controls = el("div", { class: "layout-controls" }, presets, toggles);
    window.addEventListener("resize", () => this.render());
    this.render();
  }

  apply(preset: Preset): void {
    const all = preset !== "globe";
    this.preset = preset;
    this.open.scenario_open = this.open.inspector_open = this.open.profile_open = all;
    this.open.timeline_open = true;
    this.render();
    void saveSettings({ preset, ...this.open });
  }

  togglePreset(): void { this.apply(this.preset === "globe" ? "analysis" : "globe"); }
  isOpen(key: OpenKey): boolean { return this.open[key]; }

  toggle(key: OpenKey, open = !this.open[key]): void {
    this.open[key] = open;
    this.render();
    void saveSettings({ [key]: open });
  }

  /** The collapse button of a panel's own header. */
  collapse(key: OpenKey, label: string): HTMLButtonElement {
    return button(`Collapse ${label}`, () => this.toggle(key), { class: "plain" }, svg("svg", { viewBox: "0 0 14 14", width: 14, height: 14, class: "icon", "aria-hidden": "true" }, svg("path", { d: "M3 9l4-4 4 4" })));
  }

  private limit(key: SizeKey): number {
    const { least, most } = SIZES[key];
    const { scenario_width_px: left, inspector_width_px: right } = this.sizes;
    const width = this.root.clientWidth - 44;
    const room = {
      scenario_width_px: width - (this.open.inspector_open ? right : 0) - GLOBE_LEAST.width - 10,
      inspector_width_px: width - (this.open.scenario_open ? left : 0) - GLOBE_LEAST.width - 10,
      profile_width_px: width - (this.open.scenario_open ? left : 0) - 360,
      bottom_height_px: this.root.clientHeight - 44 - 24 - GLOBE_LEAST.height - 5,
    }[key];
    return Math.max(least, Math.min(most, room));
  }

  private shown(key: SizeKey): number {
    const review = this.preset === "review" && key === "inspector_width_px";
    const wanted = review ? Math.round(this.root.clientWidth / 2) : this.sizes[key];
    return Math.min(this.limit(key), Math.max(SIZES[key].least, wanted));
  }

  private splitter(key: SizeKey, axis: "x" | "y", direction: 1 | -1): HTMLElement {
    const names = { scenario_width_px: "scenario", inspector_width_px: "inspector", profile_width_px: "profile", bottom_height_px: "bottom" };
    const bar = el("div", {
      class: `splitter ${axis} split-${names[key]}`, role: "separator", tabindex: 0,
      "aria-orientation": axis === "x" ? "vertical" : "horizontal", "aria-label": `Resize ${names[key]} panel`, "aria-valuenow": 0,
    });
    const resize = (size: number): void => {
      if (key === "inspector_width_px" && this.preset === "review") this.preset = "analysis";
      this.sizes[key] = Math.round(Math.min(this.limit(key), Math.max(SIZES[key].least, size)));
      this.render();
    };
    bar.addEventListener("pointerdown", (down) => {
      const start = axis === "x" ? down.clientX : down.clientY;
      const size = this.shown(key);
      bar.setPointerCapture(down.pointerId);
      const move = (e: PointerEvent): void => resize(size + direction * ((axis === "x" ? e.clientX : e.clientY) - start));
      bar.addEventListener("pointermove", move);
      bar.addEventListener("pointerup", () => {
        bar.removeEventListener("pointermove", move);
        void saveSettings({ [key]: this.sizes[key] });
      }, { once: true });
      down.preventDefault();
    });
    bar.addEventListener("keydown", (e) => {
      const sign = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
      if (!sign) return;
      e.preventDefault();
      e.stopPropagation();
      resize(this.shown(key) + direction * sign * 10);
      void saveSettings({ [key]: this.sizes[key] });
    });
    return bar;
  }

  private render(): void {
    for (const [key, size] of Object.entries(SIZES)) {
      this.root.style.setProperty(size.variable, `${this.shown(key as SizeKey)}px`);
      const name = { scenario_width_px: "scenario", inspector_width_px: "inspector", profile_width_px: "profile", bottom_height_px: "bottom" }[key as SizeKey];
      this.root.querySelector(`.split-${name}`)?.setAttribute("aria-valuenow", String(this.shown(key as SizeKey)));
    }
    for (const [key] of PANELS) {
      this.root.classList.toggle(`no-${key.replace("_open", "")}`, !this.open[key]);
      this.panelButtons.get(key)?.setAttribute("aria-pressed", String(this.open[key]));
    }
    for (const [name, one] of this.presetButtons) one.setAttribute("aria-pressed", String(name === this.preset));
    this.root.dispatchEvent(new Event("layout"));
  }
}
