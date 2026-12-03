// Bundles the viewer with esbuild (decision 0025). Run by tools/build_viewer.py:
//   node bundle.mjs <default|online> <output folder>
//
// Cesium's online services are replaced here, at build time. The default bundle has none of
// them. The online bundle keeps ion only, without the access token that CesiumJS ships.
import { build } from "esbuild";
import { cp, mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { dirname, join, sep } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const [variant, out] = process.argv.slice(2);
if (!["default", "online"].includes(variant) || !out) {
  console.error("usage: node bundle.mjs <default|online> <output folder>");
  process.exit(2);
}
const engine = join(here, "node_modules", "@cesium", "engine");

// Modules of @cesium/engine that only serve an online service.
const THIRD_PARTY =
  /^(ArcGis|ArcGIS|Azure2D|Bing|Google|ITwin|Mapbox|OpenStreetMap|Pelias|OpenCage|VRTheWorld|I3S|createGoogle|createOsm|createTangramOsm)/;
const ION = /^(Ion|createWorld)/;
const KEPT_ONLINE = /^(Ion|IonResource|createWorldTerrainAsync)\.js$/;

// Workers for terrain tiles and for drawing entities. The others load formats and services
// that the viewer never uses.
const WORKERS =
  /^(combineGeometry|createGeometry|create(?!VectorTile|Vertices|TaskProcessor)\w+Geometry|createVerticesFrom(Heightmap|QuantizedTerrainMesh)|incrementallyBuildTerrainPicker|transferTypedArrayTest|upsampleQuantizedTerrainMesh)\.js$/;

// Strings that hold web addresses outside the stubbed modules: [file, find, replace]. The build
// fails if one is not found, so a CesiumJS update cannot bring an address back unnoticed.
const PATCHES = [
  ["B3dmParser.js", / from https:\/\/github\.com[^"`]*/g, ""],
  ["BillboardCollection.js", /see: https:\/\/github\.com[^"]*/g, "see the CesiumJS issue tracker."],
  ["CreditDisplay.js", /logo\.indexOf\("http:\/\/"\) !== 0 &&\s*logo\.indexOf\("https:\/\/"\) !== 0/, "!/^https?:/.test(logo)"],
  ["CreditDisplay.js", /<a href="https:\/\/cesium\.com\/" target="_blank">(<img [^>]*>)<\/a>/g, "$1"],
  // Inline styles, which the policy blocks; our own credit styles are in app.css.
  ["CreditDisplay.js", /^  appendCss\(container\);$/m, ""],
  ["CreditDisplay.js", / style="vertical-align: -7px"/g, ""],
  ["FeatureDetection.js", /\.setAttribute\(\s*"style",\s*("image-rendering[^;]*;" \+ "[^"]*"),?\s*\)/, ".style.cssText = $1"],
  ["Context.js", /\s*Visit http:\/\/get\.webgl\.org\./g, ""],
  ["CesiumWidget.js", /Visit <a href="http:\/\/get\.webgl\.org">[^<]*<\/a> to verify/g, "Verify"],
  ["getClippingFunction.js", /\/\/ HLSL compiler bug[^\n]*/g, ""],
];
const patched = new Set();

function isStubbed(file, folder) {
  // createGeometry.js imports its neighbours by pattern, so unused workers must be stubs too.
  if (folder === "Workers" && file !== "createTaskProcessorWorker.js") return !WORKERS.test(file);
  if (THIRD_PARTY.test(file)) return true;
  return ION.test(file) && !(variant === "online" && KEPT_ONLINE.test(file));
}

const cesiumPlugin = {
  name: "cesium-offline",
  setup(b) {
    const source = /[\\/]@cesium[\\/](engine|core)[\\/]Source[\\/].*\.js$/;
    // Decoders for 3D model formats the viewer never loads. They start WebAssembly on import,
    // which the content security policy blocks.
    b.onResolve({ filter: /^(@spz-loader\/core|@cesium\/wasm-splats|meshoptimizer|draco3d)/ }, (a) => ({
      path: a.path,
      namespace: "unused-decoder",
    }));
    b.onLoad({ filter: /.*/, namespace: "unused-decoder" }, () => ({
      contents: "module.exports = {};",
      loader: "js",
    }));
    b.onLoad({ filter: source }, async ({ path }) => {
      const [folder, file] = path.split(sep).slice(-2);
      if (isStubbed(file, folder)) {
        const name = file.replace(/\.js$/, "");
        return {
          contents: `export default function ${name}() { throw new Error("${name} is not in this build"); }`,
          loader: "js",
        };
      }
      let text = await readFile(path, "utf8");
      if (file === "Ion.js") text = text.replace(/"eyJ[^"]*"/g, '""');
      // Shader comments hold web addresses. GLSL has no strings, so this cannot cut code.
      if (path.includes(`${sep}Shaders${sep}`))
        text = text.replace(/\/\*[\s\S]*?\*\//g, " ").replace(/\/\/[^\n]*?(?=\\n|\n|$)/g, "");
      PATCHES.forEach(([name, find, replacement], i) => {
        if (file !== name) return;
        const before = text;
        text = text.replace(find, replacement);
        if (text !== before) patched.add(i);
      });
      return { contents: text, loader: "js" };
    });
  },
};

const options = {
  bundle: true,
  minify: true,
  format: "esm",
  target: "es2022",
  legalComments: "none", // the notices are shipped as files (Stage 14)
  define: { __ONLINE__: String(variant === "online") },
  plugins: [cesiumPlugin],
  logLevel: "warning",
};

await mkdir(out, { recursive: true });
const result = await build({
  ...options,
  entryPoints: [join(here, "src", "main.ts")],
  outfile: join(out, "app.js"),
  metafile: true,
});
await build({
  ...options,
  entryPoints: [join(here, "src", "app.css")],
  outfile: join(out, "app.css"),
  external: ["*.woff2"],
});
await cp(join(here, "src", "index.html"), join(out, "index.html"));
// Only the assets the viewer uses: the vendors' logos and the sky pictures are left out.
for (const asset of ["approximateTerrainHeights.json", "IAU2006_XYS", "Textures/waterNormalsSmall.jpg"])
  await cp(join(engine, "Build", "Assets", asset), join(out, "cesium", "Assets", asset), {
    recursive: true,
  });
for (const [family, faces] of [
  ["Sans", ["Regular", "Medium", "SemiBold"]],
  ["Mono", ["Regular", "Medium"]],
])
  for (const face of faces) {
    const font = `IBMPlex${family}-${face}.woff2`;
    const from = join(here, "node_modules", "@ibm", `plex-${family.toLowerCase()}`, "fonts", "complete", "woff2", font);
    await cp(from, join(out, "fonts", font));
  }
// Workers are built from source: Cesium's prebuilt ones cannot be scanned for online addresses.
const workers = (await readdir(join(engine, "Source", "Workers"))).filter(
  (f) => WORKERS.test(f),
);
await build({
  ...options,
  entryPoints: workers.map((f) => join(engine, "Source", "Workers", f)),
  outdir: join(out, "cesium", "Workers"),
  splitting: true,
});
PATCHES.forEach(([name, find], i) => {
  if (!patched.has(i)) throw new Error(`${name}: ${find} was not found; check this CesiumJS version`);
});
await writeFile(
  join(here, "node_modules", `.meta-${variant}.json`),
  JSON.stringify(result.metafile),
);
