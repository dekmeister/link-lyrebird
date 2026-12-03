// The 3D globe: local terrain and imagery, the core's CZML, tracks by margin state and the
// overlays (docs/ui/UI-SPEC.md section 5.4). Positions move smoothly between steps, which is
// cosmetic; every number shown is of a stored step.
import { BoundingSphere, Cartesian2, Cartesian3, Cartographic, Color, HeadingPitchRange, JulianDate, Matrix4, Rectangle } from "@cesium/core";
import {
  buildModuleUrl, CesiumTerrainProvider, CesiumWidget, Credit, CreditDisplay, CzmlDataSource,
  GeographicTilingScheme, ImageryLayer, Material, PolylineCollection, SceneTransforms,
  ScreenSpaceEventHandler, ScreenSpaceEventType, UrlTemplateImageryProvider,
} from "@cesium/engine";
import type { Api, Link } from "./api.ts";
import { badge, button, el, glyph, STATE_WORD, svg, token } from "./dom.ts";
import type { MarginState } from "./dom.ts";
import { coordinates, degrees, height, km, signedDb } from "./format.ts";
import { isHidden } from "./panels.ts";
import type { Store } from "./store.ts";
import type { Feature } from "./trace.ts";
import { tracedParts } from "./trace.ts";

interface TileLayer { max_zoom: number; bounds_deg: [number, number, number, number] }
type TerrainProvider = CesiumWidget["terrainProvider"];
export interface TilesInfo { terrain: TileLayer | null; imagery: TileLayer | null }
interface Track { columns: { time_s: number[]; lat_rad: (number | null)[]; lon_rad: (number | null)[]; height_m: (number | null)[] } | null }
const PIECE = 100; // points per track polyline, so that "past" is switched by whole pieces

function imagery(name: "imagery" | "coverage", info: TileLayer): ImageryLayer {
  return new ImageryLayer(new UrlTemplateImageryProvider({
    // Tile rows count north in our folders and south in Cesium's {y}.
    url: `tiles/${name}/{z}/{x}/{reverseY}.png`,
    tilingScheme: new GeographicTilingScheme(),
    maximumLevel: info.max_zoom,
    rectangle: Rectangle.fromDegrees(...info.bounds_deg),
  }));
}
const colour = (name: string): Color => Color.fromCssColorString(token(name));

function lineMaterial(state: MarginState): Material {
  if (state === "good") return Material.fromType("PolylineOutline", { color: colour("--globe-good"), outlineColor: colour("--globe-casing"), outlineWidth: 1.5 });
  const [length, pattern] = state === "marginal" ? [12, 0b1111111111100000] : [5, 0b1111110000000000];
  return Material.fromType("PolylineDash", { color: colour(`--globe-${state}`), gapColor: colour("--globe-casing"), dashLength: length, dashPattern: pattern });
}

export interface Globe { widget: CesiumWidget; layers: Record<string, boolean> }

export async function createGlobe(store: Store, api: Api, host: HTMLElement, tiles: boolean, worldTerrain: (() => Promise<TerrainProvider | null>) | null, onlineShown: (on: boolean) => void): Promise<Globe> {
  // Present in CesiumJS, missing from its type file.
  (buildModuleUrl as unknown as { setBaseUrl(url: string): void }).setBaseUrl(new URL("cesium/", document.baseURI).href);
  CreditDisplay.cesiumCredit = new Credit("CesiumJS", true);
  const credits = el("div", { class: "globe-credits" });
  const widget = new CesiumWidget(host, {
    baseLayer: false, skyBox: false, skyAtmosphere: false, creditContainer: credits, creditViewport: credits,
    scene3DOnly: true, showRenderLoopErrors: false, shouldAnimate: false,
    requestRenderMode: true, // a still view costs nothing on a weak machine
  });
  host.append(credits);
  const { scene, camera } = widget;
  scene.globe.showGroundAtmosphere = false;
  scene.globe.showWaterEffect = false;
  scene.globe.depthTestAgainstTerrain = false; // a link behind a ridge must still be seen
  scene.globe.baseColor = colour("--globe-building");
  const shown = { local: false, online: false };
  let local: TerrainProvider | null = null;
  let online: TerrainProvider | null = null;
  const flat = widget.terrainProvider;
  const chooseTerrain = (): void => {
    widget.terrainProvider = (shown.online ? online : null) ?? (shown.local ? local : null) ?? flat;
    onlineShown(shown.online && online !== null);
    scene.requestRender();
  };
  const layers: Record<string, { label: string; set: (on: boolean) => void; on: boolean }> = {};
  let home: Rectangle | null = null;
  if (tiles) {
    const info = (await (await fetch("tiles/tiles.json")).json()) as TilesInfo;
    if (info.imagery) {
      const one = imagery("imagery", info.imagery);
      scene.imageryLayers.add(one);
      layers.imagery = { label: "Imagery", on: true, set: (on) => { one.show = on; } };
    }
    if (info.terrain) {
      local = await CesiumTerrainProvider.fromUrl("tiles/terrain");
      shown.local = true;
      layers.terrain = { label: "Terrain", on: true, set: (on) => { shown.local = on; chooseTerrain(); } };
      // On top of the imagery, because it says where the surface is not real terrain.
      const marks = imagery("coverage", info.terrain);
      scene.imageryLayers.add(marks);
      layers.coverage = { label: "No terrain data", on: true, set: (on) => { marks.show = on; } };
    }
    const bounds = (info.terrain ?? info.imagery)?.bounds_deg;
    if (bounds) home = Rectangle.fromDegrees(...bounds);
  }

  if (worldTerrain) {
    online = await worldTerrain();
    shown.online = true;
    layers.online = { label: "Online terrain", on: true, set: (on) => { shown.online = on; chooseTerrain(); } };
  }
  chooseTerrain();

  // Time: continuous seconds from the epoch, as in the core. No UTC arithmetic here.
  const epoch = JulianDate.fromIso8601(store.manifest.scenario.epoch_utc);
  const at = (time_s: number): JulianDate => JulianDate.addSeconds(epoch, time_s, new JulianDate());
  widget.clock.shouldAnimate = false;
  const czml = await CzmlDataSource.load(api.url("czml"));
  await widget.dataSources.add(czml);
  // Loading CZML can set the clock from its document packet.
  widget.clock.shouldAnimate = false;
  widget.clock.currentTime = at(store.state.time_s);
  const entity = (id: string) => czml.entities.getById(id);
  const place = (id: string): Cartesian3 | undefined => entity(id)?.position?.getValue(widget.clock.currentTime) as Cartesian3 | undefined;

  // Buildings, as stored by the run.
  const buildings = await api.get<{ columns: { building: number[]; polygon: number[]; ring: number[]; lat_rad: number[]; lon_rad: number[]; base_m: (number | null)[]; top_m: (number | null)[] } | null }>("buildings");
  if (buildings.columns) {
    const c = buildings.columns;
    const shapes = new Map<string, { rings: Cartesian3[][]; base: number | null; top: number | null }>();
    c.building.forEach((b, i) => {
      const id = `${b}/${c.polygon[i]}`;
      const shape = shapes.get(id) ?? { rings: [], base: c.base_m[i]!, top: c.top_m[i]! };
      (shape.rings[c.ring[i]!] ??= []).push(Cartesian3.fromRadians(c.lon_rad[i]!, c.lat_rad[i]!));
      shapes.set(id, shape);
    });
    const added = [...shapes].map(([id, s]) => widget.entities.add({
      id: `building/${id}`,
      polygon: {
        hierarchy: { positions: s.rings[0]!, holes: s.rings.slice(1).map((positions) => ({ positions, holes: [] })) } as never,
        // A missing base or top is not assumed: the footprint is then drawn flat on the surface.
        ...(s.base !== null && s.top !== null ? { height: s.base, extrudedHeight: s.top } : {}),
        material: colour("--globe-building-top"), outline: s.base !== null && s.top !== null, outlineColor: colour("--globe-casing"),
      },
    }));
    layers.buildings = { label: "Buildings", on: true, set: (on) => { for (const e of added) e.show = on; } };
  }

  // Tracks, coloured by the state of the active link.
  const moving = store.manifest.platforms.filter((p) => p.kind !== "fixed").map((p) => p.id);
  const tracks = new Map<string, { time_s: number[]; points: (Cartesian3 | null)[] }>();
  await Promise.all(moving.map(async (id) => {
    const { columns: c } = await api.get<Track>("tracks", { platform: id });
    if (c) tracks.set(id, { time_s: c.time_s, points: c.time_s.map((_, i) => (c.lat_rad[i] === null ? null : Cartesian3.fromRadians(c.lon_rad[i]!, c.lat_rad[i]!, c.height_m[i]!))) });
  }));
  const future = scene.primitives.add(new PolylineCollection()) as PolylineCollection;
  const halo = scene.primitives.add(new PolylineCollection()) as PolylineCollection;
  const past = scene.primitives.add(new PolylineCollection()) as PolylineCollection;
  let pieces: { end_s: number; start_s: number; platform: string; line: { show: boolean }; state: MarginState }[] = [];
  const onLink = (link: Link): string[] => [link.tx, link.rx].map((ref) => ref.split("/")[0]!);
  let showTracks = true;
  const buildTracks = (): void => {
    for (const c of [future, halo, past]) c.removeAll();
    pieces = [];
    const { summary, link } = store.state;
    for (const [platform, track] of tracks) {
      const stretches: [number, number][] = [];
      let from = -1;
      track.points.forEach((p, i) => {
        if (p && from < 0) from = i;
        if (from >= 0 && (!p || i === track.points.length - 1)) { stretches.push([from, p ? i : i - 1]); from = -1; }
      });
      const line = (into: PolylineCollection, first: number, last: number, width: number, material: Material) =>
        into.add({ positions: track.points.slice(first, last + 1) as Cartesian3[], width, material }) as unknown as { show: boolean; id?: unknown };
      const active = onLink(store.link()).includes(platform);
      const states = active ? summary?.states ?? [] : [{ state: "no_data" as const, start_s: -Infinity, end_s: Infinity }];
      for (const [first, last] of stretches) {
        if (last <= first) continue;
        line(future, first, last, 2, Material.fromType("PolylineDash", { color: colour("--globe-track-future"), gapColor: Color.TRANSPARENT, dashLength: 6 }));
        for (const s of states) {
          let a = first;
          while (a <= last && track.time_s[a]! < s.start_s) a += 1;
          let b = a;
          while (b < last && track.time_s[b]! < s.end_s) b += 1;
          for (let i = a; i < b; i += PIECE) {
            const end = Math.min(b, i + PIECE);
            const material = s.state === "no_data" ? Material.fromType("Color", { color: colour("--globe-track-future") }) : lineMaterial(s.state);
            pieces.push({ start_s: track.time_s[i]!, end_s: track.time_s[end]!, platform, line: line(past, i, end, s.state === "no_data" ? 2 : 5.4, material), state: s.state });
          }
        }
        if (active) for (const f of store.flags) if (f.link_id === link) {
          const a = track.time_s.findIndex((t, i) => i >= first && t >= f.start_s);
          let b = a;
          while (b < last && b >= 0 && track.time_s[b]! < f.end_s) b += 1;
          if (a >= 0 && b > a) line(halo, a, b, 11, Material.fromType("Color", { color: colour("--globe-flag").withAlpha(0.45) }));
        }
      }
    }
    showPast();
  };
  const showPast = (): void => {
    future.show = halo.show = past.show = showTracks;
    for (const p of pieces) p.line.show = p.end_s <= store.state.time_s && !isHidden(store.state.hidden, store, p.platform);
  };
  layers.track = { label: "Track", on: true, set: (on) => { showTracks = on; showPast(); } };

  const applyVisibility = (): void => {
    const { hidden } = store.state;
    const show = (id: string, on: boolean): void => { const e = entity(id); if (e) e.show = on; };
    for (const p of store.manifest.platforms) {
      show(`platform/${p.id}`, !isHidden(hidden, store, p.id));
      for (const a of p.antennas) show(`boresight/${p.id}/${a.id}`, !isHidden(hidden, store, `${p.id}/${a.id}`));
    }
    for (const l of store.manifest.links) {
      const on = !isHidden(hidden, store, `link:${l.id}`);
      show(`link/${l.id}`, on);
      show(`flag/${l.id}`, on);
    }
    showPast();
  };

  // Overlays in HTML, kept on their points at every frame.
  const overlay = el("div", { class: "globe-overlay" });
  host.append(overlay);
  const linkChip = el("div", { class: "globe-chip", "data-overlay": "link" });
  const linkFlags = el("div", { class: "globe-tags", "data-overlay": "link-flags" });
  const callout = el("div", { class: "card callout", "data-overlay": "callout", hidden: true });
  const marks = { tx: el("div", { class: "trace-box" }), rx: el("div", { class: "trace-box" }), link: el("div", { class: "trace-box" }), edge: el("div", { class: "trace-box" }) } as Record<Feature, HTMLElement>;
  for (const [name, node] of Object.entries(marks)) {
    node.dataset.trace = name;
    node.hidden = true;
    node.append(svg("svg", { viewBox: "0 0 28 28", width: 28, height: 28, "aria-hidden": "true" }, svg("path", { d: "M1 8V1H8M20 1H27V8M27 20V27H20M8 27H1V20" })), el("span", {}));
  }
  const names = store.manifest.platforms.map((p) => {
    const node = el("div", { class: "globe-label" }, p.kind === "fixed" ? svg("svg", { class: "icon", viewBox: "0 0 14 14", width: 14, height: 14, "aria-hidden": "true" }, svg("path", { d: "M7 13V5M4 13h6M3 2a6 6 0 0 0 0 5M11 2a6 6 0 0 1 0 5" })) : null, p.id);
    overlay.append(node);
    return { id: p.id, node };
  });
  overlay.append(linkChip, linkFlags, callout, ...Object.values(marks));
  let open = moving[0] ?? null;
  const screen = new Cartesian2();
  const put = (node: HTMLElement, position: Cartesian3 | undefined, dx = 0, dy = 0): void => {
    const seen = position && SceneTransforms.worldToWindowCoordinates(scene, position, screen);
    const inside = !!seen && screen.x > -50 && screen.y > -50 && screen.x < host.clientWidth + 50 && screen.y < host.clientHeight + 50;
    node.hidden = !inside || node.dataset.off === "true";
    if (inside) {
      // The callout stays whole inside the globe; the other marks keep to their points.
      const [w, h] = node === callout ? [host.clientWidth - node.offsetWidth - 4, host.clientHeight - node.offsetHeight - 4] : [Infinity, Infinity];
      node.style.left = `${Math.round(Math.min(w, screen.x + dx))}px`;
      node.style.top = `${Math.round(Math.min(h, node === callout ? Math.max(60, screen.y + dy) : screen.y + dy))}px`;
    }
  };
  const dropLines = scene.primitives.add(new PolylineCollection()) as PolylineCollection;
  const drops = moving.map((id) => ({ id, line: dropLines.add({ width: 1.5, material: Material.fromType("PolylineDash", { color: colour("--globe-label"), gapColor: Color.TRANSPARENT, dashLength: 8 }), show: false }) as unknown as { show: boolean; positions: Cartesian3[] } }));
  const middle = new Cartesian3();
  const edgePoint = new Cartesian3();
  scene.postUpdate.addEventListener(() => {
    const link = store.link();
    const [tx, rx] = [place(`antenna/${link.tx}`), place(`antenna/${link.rx}`)];
    const mid = tx && rx ? Cartesian3.midpoint(tx, rx, middle) : undefined;
    put(linkChip, mid, 12, -14);
    put(linkFlags, mid, 12, 16);
    put(marks.tx, tx, -14, -14);
    put(marks.rx, rx, -14, -14);
    put(marks.link, mid, -14, -14);
    const { profile } = store.state;
    const [d, length] = [profile?.bullington_distance_m, profile?.columns?.distance_m?.at(-1)];
    // The mark is put on the drawn link line at the stored distance; no height is stored for it.
    put(marks.edge, tx && rx && typeof d === "number" && typeof length === "number" && length > 0 ? Cartesian3.lerp(tx, rx, d / length, edgePoint) : undefined, -14, -14);
    for (const n of names) put(n.node, place(`platform/${n.id}`), 10, 6);
    if (open) put(callout, place(`platform/${open}`), 26, -130);
    for (const { id, line } of drops) {
      const here = place(`platform/${id}`);
      const c = here && Cartographic.fromCartesian(here);
      // The drawn surface, for the eye only.
      const ground = c && scene.globe.getHeight(c);
      line.show = showTracks && ground !== undefined && !isHidden(store.state.hidden, store, id);
      if (here && c && ground !== undefined) line.positions = [here, Cartesian3.fromRadians(c.longitude, c.latitude, ground)];
    }
  });
  const overlays = (): void => {
    const { display, platforms, hidden } = store.state;
    const link = store.link();
    const off = isHidden(hidden, store, `link:${link.id}`);
    const margin = display?.rows.find((r) => r.key === "margin");
    const state = display?.state ?? "no_data";
    linkChip.className = `globe-chip ${state}`;
    linkChip.replaceChildren(glyph(state), el("span", {}, `${link.id} ${signedDb(margin?.value)} ${STATE_WORD[state]}`));
    linkChip.dataset.off = String(off);
    // A flag on a whole step or on an end belongs at the aircraft; one on the path at the link.
    const path = store.activeFlags().filter((f) => f.term === "basic_loss" || f.term === "polarisation_loss");
    const step = store.activeFlags().filter((f) => !path.includes(f));
    linkFlags.replaceChildren(...path.map((f) => badge(f.id, f.text)));
    linkFlags.dataset.off = String(off || !path.length);
    callout.dataset.off = String(open === null || isHidden(hidden, store, open));
    if (open) {
      const pose = platforms?.platforms[open];
      const mine = onLink(link).indexOf(open);
      const look = mine === 0 ? platforms?.looks[link.id]?.from_rx : mine === 1 ? platforms?.looks[link.id]?.from_tx : undefined;
      const other = mine === 0 ? link.rx : link.tx;
      const fact = (name: string, value: string): Node[] => [el("dt", {}, name), el("dd", { class: "num" }, value)];
      callout.replaceChildren(el("div", { class: "callout-title" }, el("strong", {}, open), ...step.map((f) => badge(f.id, f.text))),
        el("dl", {}, ...(mine >= 0 ? [...fact("Range", km(look?.range_m)), ...fact(`Elev from ${other.split("/")[0]}`, degrees(look?.elevation_rad)), ...fact(`Az from ${other.split("/")[0]}`, degrees(look?.azimuth_rad))] : []),
          ...fact("Height", height(pose?.height_m)), ...fact("Heading", degrees(typeof pose?.yaw_rad === "number" && pose.yaw_rad < 0 ? pose.yaw_rad + 2 * Math.PI : pose?.yaw_rad))));
    }
    const traced = tracedParts(store).globe;
    const label = display?.rows.find((r) => r.key === store.state.traced)?.label ?? "";
    for (const [name, node] of Object.entries(marks)) {
      node.dataset.off = String(!traced.includes(name as Feature));
      node.querySelector("span")!.textContent = name === "edge" ? "Bullington point" : label;
    }
    // Hidden at once; shown by the next frame, which knows where.
    for (const node of [linkChip, linkFlags, callout, ...Object.values(marks)]) if (node.dataset.off === "true") node.hidden = true;
    names.forEach((n) => { n.node.dataset.off = String(isHidden(hidden, store, n.id)); });
  };

  // Picking and the cursor card.
  const handler = new ScreenSpaceEventHandler(scene.canvas);
  handler.setInputAction((e: { position: Cartesian2 }) => {
    const id = (scene.pick(e.position) as { id?: { id?: string } } | undefined)?.id?.id ?? "";
    if (id.startsWith("platform/")) { open = open === id.slice(9) ? null : id.slice(9); overlays(); scene.requestRender(); }
    if (id.startsWith("link/") || id.startsWith("flag/")) store.set({ link: id.slice(5) });
  }, ScreenSpaceEventType.LEFT_CLICK);
  const where = el("span", { class: "num" }, "—");
  const bar = el("span", { class: "scale-bar", "aria-hidden": "true" });
  const barText = el("span", { class: "num" });
  handler.setInputAction((e: { endPosition: Cartesian2 }) => {
    const ray = camera.getPickRay(e.endPosition);
    const hit = ray && scene.globe.pick(ray, scene);
    const c = hit && Cartographic.fromCartesian(hit);
    where.textContent = c ? `${coordinates(c.latitude, c.longitude)} · ${height(c.height)}` : "—";
  }, ScreenSpaceEventType.MOUSE_MOVE);

  // Cards.
  const layerCard = el("fieldset", { class: "card layers" }, el("legend", {}, "Layers"), ...Object.entries(layers).map(([name, one]) => {
    const box = el("input", { type: "checkbox", checked: true, "data-layer": name });
    box.addEventListener("change", () => { one.on = box.checked; one.set(box.checked); scene.requestRender(); });
    return el("label", {}, box, one.label);
  }));
  const limit = store.state.summary?.marginal_margin_db ?? 3;
  const legendRow = (state: MarginState, range: string): HTMLElement => el("div", { class: "legend-row" }, glyph(state), svg("svg", { width: 28, height: 6, class: `legend-line ${state}`, "aria-hidden": "true" }, svg("path", { d: "M0 3H28" })), el("span", {}, STATE_WORD[state]), el("span", { class: "num about" }, range));
  const legend = el("div", { class: "card legend" });
  const drawLegend = (): void => {
    const m = signedDb(store.state.summary?.marginal_margin_db ?? limit).replace("+", "");
    legend.replaceChildren(el("strong", {}, "Link margin"), legendRow("good", `≥ ${m}`), legendRow("marginal", `0.0 to ${m}`), legendRow("failed", "< 0.0 dB"),
      el("div", { class: "legend-row" }, badge("F"), el("span", {}, "Flagged result")));
  };
  const jump = matchMedia("(prefers-reduced-motion: reduce)");
  const sphere = (): BoundingSphere => {
    const points = [...tracks.values()].flatMap((t) => t.points.filter((p): p is Cartesian3 => p !== null));
    for (const p of store.manifest.platforms) { const here = place(`platform/${p.id}`); if (here) points.push(here); }
    return BoundingSphere.fromPoints(points);
  };
  const fit = (pitch: number, heading = 0): void => {
    free();
    const s = sphere();
    if (s.radius === 0 && home) camera.setView({ destination: home });
    else camera.flyToBoundingSphere(s, { duration: jump.matches ? 0 : 0.8, offset: new HeadingPitchRange(heading, pitch, Math.max(500, s.radius * 3)) });
  };
  const free = (): void => { widget.trackedEntity = undefined; camera.lookAtTransform(Matrix4.IDENTITY); };
  const symbol = (d: string): SVGElement => svg("svg", { class: "icon", viewBox: "0 0 14 14", width: 14, height: 14, "aria-hidden": "true" }, svg("path", { d }));
  const cameras = el("div", { class: "card cameras", role: "group", "aria-label": "Camera" },
    button("Follow aircraft", () => { const e = entity(`platform/${open ?? moving[0] ?? ""}`); if (e) widget.trackedEntity = e; scene.requestRender(); }, {}, symbol("M7 1v12M1 7h12M7 4a3 3 0 1 0 0 6a3 3 0 0 0 0-6")),
    button("Top-down", () => fit(-Math.PI / 2), {}, symbol("M2 2h10v10H2zM7 5v4M5 7h4")),
    button("Free orbit", () => free(), {}, symbol("M1 7c3-5 9-5 12 0c-3 5-9 5-12 0")),
    button("Reset north", () => fit(-0.6), {}, symbol("M7 1l4 11l-4-3l-4 3z")),
    button("Globe full screen", () => { if (document.fullscreenElement) void document.exitFullscreen(); else void host.requestFullscreen(); }, {}, symbol("M1 5V1h4M9 1h4v4M13 9v4H9M5 13H1V9")));
  const cursorCard = el("div", { class: "card cursor-card" }, el("div", {}, bar, barText), el("span", { class: "about" }, "Display terrain at the pointer"), where);
  overlay.append(layerCard, cameras, legend, cursorCard);
  // Entities are built over several frames, so keep drawing until they are done.
  scene.postRender.addEventListener(() => { if (!widget.dataSourceDisplay.ready) scene.requestRender(); });
  let framed = 0;
  scene.postRender.addEventListener(() => {
    if (camera.positionCartographic.height === framed) return;
    framed = camera.positionCartographic.height;
    // Ground distance of 100 pixels at the middle of the view.
    const { clientWidth: w, clientHeight: h } = scene.canvas;
    const pick = (px: number): Cartesian3 | undefined => { const r = camera.getPickRay(new Cartesian2(px, h / 2)); return r && scene.globe.pick(r, scene); };
    const [a, b] = [pick(w / 2 - 50), pick(w / 2 + 50)];
    barText.textContent = a && b ? km(Cartesian3.distance(a, b)) : "";
    bar.hidden = !(a && b);
  });

  store.subscribe((state, changed) => {
    const any = (...keys: string[]): boolean => keys.some((k) => changed.has(k as "link"));
    if (any("time_s")) { widget.clock.currentTime = at(state.time_s); showPast(); }
    if (any("summary", "link")) { buildTracks(); drawLegend(); }
    if (any("hidden")) applyVisibility();
    if (any("display", "platforms", "hidden", "traced", "link")) overlays();
    scene.requestRender();
  });
  buildTracks();
  applyVisibility();
  overlays();
  drawLegend();
  fit(-0.6);
  return { widget, layers: Object.fromEntries(Object.entries(layers).map(([k, v]) => [k, v.on])) };
}
