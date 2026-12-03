// Cesium ion, for the opt-in online build only (design doc 12.6). The default build drops this:
// its IonResource is a stub, and main.ts calls nothing here when __ONLINE__ is false.
import { createWorldTerrainAsync, Ion } from "@cesium/engine";
import { saveSettings } from "./api.ts";
import type { Settings } from "./api.ts";
import { button, el } from "./dom.ts";

export function worldTerrain(token: string): ReturnType<typeof createWorldTerrainAsync> {
  Ion.defaultAccessToken = token;
  return createWorldTerrainAsync();
}

/** The rail button and its dialog. The page reloads, so that a removed token is really gone. */
export function onlineSettings(settings: Settings): HTMLElement {
  const field = el("input", { type: "password", autocomplete: "off", "aria-label": "Cesium ion access token", value: settings.ion_token ?? "" });
  const save = async (token: string | null): Promise<void> => {
    await saveSettings({ ion_token: token });
    location.reload();
  };
  const dialog = el("div", { class: "card online-dialog", role: "dialog", "aria-label": "Online map data", hidden: true },
    el("strong", {}, "Online map data"),
    el("p", {}, "With your own Cesium ion access token, the globe shows ion world terrain. That is not the terrain the analysis used. The token is kept in plain text in your viewer settings file."),
    field,
    el("div", { class: "buttons" },
      button("Save token", () => void save(field.value.trim() || null), {}, "Save token"),
      button("Remove token", () => void save(null), {}, "Remove token"),
      button("Close", () => { dialog.hidden = true; }, {}, "Close")));
  return el("div", {}, button("Online map data", () => { dialog.hidden = !dialog.hidden; if (!dialog.hidden) field.focus(); }, {}, "⚙"), dialog);
}
