// The scenario tree and the flags inbox (docs/ui/UI-SPEC.md sections 5.2 and 5.3).
import type { Layout } from "./layout.ts";
import type { Store } from "./store.ts";
import { badge, button, diamond, el, svg } from "./dom.ts";
import { clock, count, megahertz } from "./format.ts";
import { tracedParts } from "./trace.ts";

const eye = (hidden: boolean): SVGElement =>
  svg("svg", { viewBox: "0 0 16 16", width: 14, height: 14, class: "icon", "aria-hidden": "true" },
    svg("path", { d: "M1 8c3-5 11-5 14 0c-3 5-11 5-14 0z" }), svg("circle", { cx: 8, cy: 8, r: 2 }),
    hidden ? svg("path", { d: "M2 14L14 2" }) : null);

/** Hidden ids: `platform`, `platform/antenna` or `link:<id>`. Hiding changes only the globe. */
export function isHidden(hidden: ReadonlySet<string>, store: Store, id: string): boolean {
  if (hidden.has(id)) return true;
  if (id.startsWith("link:")) {
    const link = store.manifest.links.find((l) => `link:${l.id}` === id);
    return !!link && [link.tx, link.rx].some((ref) => isHidden(hidden, store, ref));
  }
  return id.includes("/") && hidden.has(id.split("/")[0]!);
}

export function scenarioPanel(store: Store, layout: Layout): void {
  const { manifest } = store;
  const tree = el("ul", { role: "tree", "aria-label": "Scenario", class: "tree" });
  const items: HTMLElement[] = [];
  const updates: (() => void)[] = [];
  const parents = new Map<HTMLElement, HTMLElement>();

  // A flat list with levels: each item's text is then its own, not its children's as well.
  const item = (parent: HTMLElement | null, name: string, about: string, id: string | null, extra: (Node | null)[] = [], activate?: () => void): HTMLElement => {
    const row = el("div", { class: "row" }, ...extra,
      el("span", { class: "names" }, el("span", { class: "name", title: name }, name), about ? el("span", { class: "about", title: about }, about) : null));
    const level = parent ? Number(parent.getAttribute("aria-level")) + 1 : 1;
    const node = el("li", { role: "treeitem", "aria-level": level, tabindex: -1, "data-id": id }, row);
    if (parent) parents.set(node, parent);
    parent?.setAttribute("aria-expanded", "true");
    const shown = el("span", { class: "visually-hidden" });
    if (id) {
      // The eye is a mouse target inside the item; the Space key does the same on the item.
      const mark = el("span", { class: "eye", title: "Show or hide on the globe" });
      mark.addEventListener("click", (e) => { e.stopPropagation(); toggle(id); });
      row.append(mark, shown);
      updates.push(() => {
        const off = isHidden(store.state.hidden, store, id);
        mark.replaceChildren(eye(off));
        node.classList.toggle("off", off);
        shown.textContent = `${off ? "hidden" : "shown"} on the globe`;
      });
    }
    row.addEventListener("click", () => { focus(node); activate?.(); });
    node.addEventListener("keydown", (e) => {
      if (e.target !== node) return;
      const move = (to: HTMLElement | null | undefined): void => { if (to) focus(to); };
      const visible = items.filter((i) => i.offsetParent !== null);
      const at = visible.indexOf(node);
      const opened = node.getAttribute("aria-expanded");
      if (e.key === "ArrowDown") move(visible[at + 1]);
      else if (e.key === "ArrowUp") move(visible[at - 1]);
      else if (e.key === "Home") move(visible[0]);
      else if (e.key === "End") move(visible.at(-1));
      else if (e.key === "ArrowRight" && opened) { if (opened === "false") expand(node, true); else move(visible[at + 1]); }
      else if (e.key === "ArrowLeft") { if (opened === "true") expand(node, false); else move(parents.get(node)); }
      else if (e.key === " " && id) toggle(id);
      else if (e.key === "Enter" && activate) activate();
      else return;
      e.preventDefault();
      e.stopPropagation();
    });
    items.push(node);
    tree.append(node);
    return node;
  };
  const focus = (node: HTMLElement): void => {
    for (const i of items) i.tabIndex = i === node ? 0 : -1;
    node.focus();
  };
  const toggle = (id: string): void => {
    const hidden = new Set(store.state.hidden);
    if (!hidden.delete(id)) hidden.add(id);
    store.set({ hidden });
  };
  const expand = (node: HTMLElement, open: boolean): void => {
    node.setAttribute("aria-expanded", String(open));
    for (const i of items) {
      let up = parents.get(i);
      while (up && up.getAttribute("aria-expanded") !== "false") up = parents.get(up);
      i.hidden = up !== undefined;
    }
  };
  const group = (name: string): HTMLElement => {
    const node = item(null, name, "", null);
    node.classList.add("heading");
    return node;
  };

  const platforms = group("Platforms");
  for (const p of manifest.platforms) {
    const node = item(platforms, p.id, p.kind === "fixed" ? "fixed site" : "moving platform", p.id);
    for (const a of p.antennas) item(node, a.id, "", `${p.id}/${a.id}`);
  }
  const links = group("Links");
  for (const l of manifest.links) {
    const radio = el("span", { class: "radio", "aria-hidden": "true" });
    const flags = el("span", { class: "link-flags" });
    const node = item(links, l.id, `${l.tx} → ${l.rx}`, `link:${l.id}`, [radio], () => store.set({ link: l.id }));
    node.querySelector(".eye")!.before(flags);
    updates.push(() => {
      const active = store.state.link === l.id;
      node.setAttribute("aria-selected", String(active));
      const n = active ? store.activeFlags().length : 0;
      flags.replaceChildren(...(n ? [badge(String(n), `${n} flags at the cursor`)] : []));
    });
  }
  const sources = group("Data sources");
  for (const f of manifest.inputs) item(sources, f.path.split(/[\\/]/).at(-1) ?? f.path, `${f.role}, ${count(f.size_bytes)} bytes`, null);
  items[0]!.tabIndex = 0;

  const flagCount = el("span", { class: "about" });
  const inbox = el("ul", { class: "inbox" });
  const rows = store.flags.map((flag) => {
    const open = button(`${flag.id} ${flag.kind} ${flag.text}`, () => {
      store.set({ playing: false, link: flag.link_id, selected: flag.term, traced: flag.term });
      store.go(flag.start_s + store.step_s / 2);
    }, { class: "flag-item" },
    diamond(), el("span", { class: "id" }, `${flag.id} · ${flag.kind}`), el("span", { class: "id when" }, clock(store.clamp(flag.start_s))),
    el("span", { class: "what" }, flag.name.replaceAll("_", " ")),
    el("span", { class: "detail" }, `${flag.text}. Link ${flag.link_id}.`));
    open.removeAttribute("aria-label"); // its own text names it
    open.dataset.flag = flag.id;
    inbox.append(el("li", {}, open));
    return { flag, open };
  });
  if (!rows.length) inbox.append(el("li", { class: "empty" }, "No flags in this run"));

  layout.regions.scenario.append(
    el("div", { class: "panel-header" }, el("h2", {}, "Scenario"), el("span", { class: "spacer" }), layout.collapse("scenario_open", "scenario and flags")),
    el("div", { class: "tree-scroll" }, el("p", { class: "scenario-name" }, manifest.scenario.name), tree),
    el("div", { class: "panel-header", id: "flags-header" }, el("h2", {}, "Flags"), flagCount),
    el("div", { class: "inbox-scroll" }, inbox));
  const render = (): void => {
    for (const update of updates) update();
    const active = new Set(store.activeFlags().map((f) => f.id));
    flagCount.textContent = `${active.size} at cursor · ${store.flags.length} total`;
    for (const { flag, open } of rows) open.classList.toggle("active", active.has(flag.id));
    const traced = tracedParts(store).tree;
    for (const i of items) i.classList.toggle("traced", traced.includes(i.dataset.id ?? ""));
  };
  store.subscribe((_, changed) => {
    if (["link", "display", "hidden", "traced"].some((k) => changed.has(k as "link"))) render();
  });
  render();
}

export const linkTitle = (store: Store): string => {
  const link = store.link();
  return `${store.manifest.scenario.name} · ${megahertz(link.frequency_hz)}`;
};
