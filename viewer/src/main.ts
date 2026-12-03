import { createGlobe } from "./globe.ts";

const root = document.documentElement;
const container = document.getElementById("globe");
if (!container) throw new Error("index.html has no #globe");
try {
  const widget = await createGlobe(container);
  // Tests and the status bar read this: "ready" once every tile in view is drawn.
  widget.scene.postRender.addEventListener(() => {
    root.dataset.globe = widget.scene.globe.tilesLoaded ? "ready" : "loading";
  });
} catch (error) {
  root.dataset.globe = "failed";
  container.textContent = `The globe cannot be drawn: ${String(error)}`;
}
