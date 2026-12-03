// The 3D globe: terrain, imagery and no-terrain marks from the local tile folder.
import { Color, Rectangle } from "@cesium/core";
import {
  buildModuleUrl,
  CesiumTerrainProvider,
  CesiumWidget,
  Credit,
  CreditDisplay,
  GeographicTilingScheme,
  ImageryLayer,
  UrlTemplateImageryProvider,
} from "@cesium/engine";

/** What `tiles.json` says about one layer (decision 0024). */
interface TileLayer {
  max_zoom: number;
  bounds_deg: [number, number, number, number];
}
export interface TilesInfo {
  terrain: TileLayer | null;
  imagery: TileLayer | null;
}

function layer(name: "imagery" | "coverage", info: TileLayer): ImageryLayer {
  return new ImageryLayer(
    new UrlTemplateImageryProvider({
      // Tile rows count north in our folders and south in Cesium's {y}.
      url: `tiles/${name}/{z}/{x}/{reverseY}.png`,
      tilingScheme: new GeographicTilingScheme(),
      maximumLevel: info.max_zoom,
      rectangle: Rectangle.fromDegrees(...info.bounds_deg),
    }),
  );
}

export async function createGlobe(container: HTMLElement): Promise<CesiumWidget> {
  // Present in CesiumJS, missing from its type file.
  (buildModuleUrl as unknown as { setBaseUrl(url: string): void }).setBaseUrl(
    new URL("cesium/", document.baseURI).href,
  );
  CreditDisplay.cesiumCredit = new Credit("CesiumJS", true);
  const credits = document.createElement("div");
  credits.className = "globe-credits";
  const widget = new CesiumWidget(container, {
    baseLayer: false,
    skyBox: false,
    skyAtmosphere: false,
    creditContainer: credits,
    creditViewport: credits,
    scene3DOnly: true,
    showRenderLoopErrors: false,
  });
  container.append(credits);
  const { scene } = widget;
  scene.globe.showGroundAtmosphere = false;
  scene.globe.showWaterEffect = false;
  scene.globe.baseColor = Color.fromCssColorString(
    getComputedStyle(document.documentElement).getPropertyValue("--globe-building").trim(),
  );
  const reply = await fetch("tiles/tiles.json");
  if (reply.ok) {
    const info = (await reply.json()) as TilesInfo;
    if (info.imagery) scene.imageryLayers.add(layer("imagery", info.imagery));
    if (info.terrain) {
      widget.terrainProvider = await CesiumTerrainProvider.fromUrl("tiles/terrain");
      // On top of the imagery, because it says where the surface is not real terrain.
      scene.imageryLayers.add(layer("coverage", info.terrain));
    }
    const bounds = (info.terrain ?? info.imagery)?.bounds_deg;
    if (bounds) widget.camera.setView({ destination: Rectangle.fromDegrees(...bounds) });
  }
  return widget;
}
