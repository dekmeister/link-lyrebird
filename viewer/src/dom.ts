// Small helpers for building elements. No inline style text: the content security policy blocks
// it, so styles are set through properties.
type Child = Node | string | null | undefined;
type Attributes = Record<string, string | number | boolean | null | undefined>;
const SVG = "http://www.w3.org/2000/svg";

function fill(node: Element, attributes: Attributes, children: Child[]): void {
  for (const [name, value] of Object.entries(attributes))
    if (value !== null && value !== undefined && value !== false)
      node.setAttribute(name, value === true ? "" : String(value));
  for (const child of children) if (child !== null && child !== undefined) node.append(child);
}

export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, attributes: Attributes = {}, ...children: Child[]
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  fill(node, attributes, children);
  return node;
}

export function svg(tag: string, attributes: Attributes = {}, ...children: Child[]): SVGElement {
  const node = document.createElementNS(SVG, tag);
  fill(node, attributes, children);
  return node;
}

export function button(
  label: string, action: () => void, attributes: Attributes = {}, ...children: Child[]
): HTMLButtonElement {
  const node = el("button", { type: "button", ...attributes }, ...(children.length ? children : [label]));
  if (children.length) node.setAttribute("aria-label", label);
  if (children.length) node.title = label;
  node.addEventListener("click", action);
  return node;
}

/** The value of a colour token, for canvases. */
export const token = (name: string): string =>
  getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** A canvas sized to its box in device pixels; returns its context and CSS size. */
export function prepare(canvas: HTMLCanvasElement): [CanvasRenderingContext2D, number, number] {
  const { clientWidth: w, clientHeight: h } = canvas;
  const ratio = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(w * ratio)) canvas.width = Math.round(w * ratio);
  if (canvas.height !== Math.round(h * ratio)) canvas.height = Math.round(h * ratio);
  const context = canvas.getContext("2d");
  if (!context) throw new Error("no 2D canvas");
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.clearRect(0, 0, w, h);
  return [context, w, h];
}

/** Round steps (1, 2 or 5 times a power of ten) that give at most `most` ticks. */
export function ticks(low: number, high: number, most: number): number[] {
  if (!(high > low)) return [low];
  const rough = (high - low) / Math.max(1, most);
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = ([1, 2, 5, 10].find((m) => m * power >= rough) ?? 10) * power;
  const out: number[] = [];
  for (let i = Math.ceil(low / step); i * step <= high; i += 1) out.push(i * step);
  return out;
}

export type MarginState = "good" | "marginal" | "failed" | "no_data";
export const STATE_WORD: Record<MarginState, string> = {
  good: "Good", marginal: "Marginal", failed: "Failed", no_data: "No data",
};
/** Filled circle, filled triangle, square with a cross: never colour alone. */
export function glyph(state: MarginState): SVGElement {
  const shapes: Record<MarginState, SVGElement[]> = {
    good: [svg("circle", { cx: 7, cy: 7, r: 4.5, class: "solid" })],
    marginal: [svg("path", { d: "M7 2 L12.5 12 L1.5 12 Z", class: "solid" })],
    failed: [svg("path", { d: "M2 2 H12 V12 H2 Z M2 2 L12 12 M12 2 L2 12", class: "open" })],
    no_data: [svg("path", { d: "M3 7 H11", class: "open" })],
  };
  return svg("svg", { class: `glyph ${state}`, viewBox: "0 0 14 14", width: 14, height: 14, "aria-hidden": "true", "data-state": state }, ...shapes[state]);
}

/** The line dash of a state, in pixels (UI-SPEC section 7). */
export const DASH: Record<MarginState, number[]> = { good: [], marginal: [8, 4], failed: [2, 3], no_data: [] };

export const diamond = (): SVGElement =>
  svg("svg", { class: "diamond", viewBox: "0 0 12 12", width: 12, height: 12, "aria-hidden": "true" },
    svg("path", { d: "M6 1 L11 6 L6 11 L1 6 Z" }));
export const badge = (text: string, title = ""): HTMLElement =>
  el("span", { class: "flag-badge id", title: title || null }, diamond(), text);

/** A drawing coordinate, to a tenth of a pixel. */
export const px = (value: number): number => Math.round(value * 10) / 10;
/** A stored value as a drawing number: missing is NaN and a pattern null is minus infinity. */
export const number = (value: unknown): number =>
  typeof value === "number" ? value : value === "-inf" ? -Infinity : value === "inf" ? Infinity : NaN;
