// Builds the web app, then PhoneLink's two halves into <outDir>/phonelink:
//   loader/ - the only code a connection directory serves (small, no app UI)
//   app/    - the phone app, served by the user's computer and signed there
import { copyFileSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { brotliCompressSync, gzipSync } from "node:zlib";
import { createHash } from "node:crypto";
import { build } from "vite";
import { buildBundledPluginAssets } from "./build-bundled-plugins.mjs";

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const flag = process.argv.indexOf("--outDir");
const out = path.resolve(root, flag > 0 ? process.argv[flag + 1] : "dist");
process.chdir(root);

await build({ root, configLoader: "native", build: { outDir: out, emptyOutDir: true } });
await buildBundledPluginAssets({
  pluginRoot: path.resolve(root, "../../../bundles/plugins"),
  outDir: out,
  toolchainNodeModules: path.join(root, "node_modules"),
  build,
});

const phone = path.join(out, "phonelink");
const scratch = path.join(phone, ".build");
async function bundle(mode) {
  process.env.KOLLAB_PHONE_OUT = scratch;
  await build({ root, configLoader: "native", mode });
  const files = readdirSync(scratch, { withFileTypes: true }).filter((entry) => entry.isFile()).map((entry) => entry.name);
  const js = files.find((name) => name === (mode === "phone-app" ? "phone-app.js" : "out.js"));
  const css = files.find((name) => name.endsWith(".css"));
  return {
    js: js ? readFileSync(path.join(scratch, js)) : null,
    css: css ? readFileSync(path.join(scratch, css)) : null,
    files: files.map((name) => ({ name, data: readFileSync(path.join(scratch, name)) })),
  };
}

const loader = path.join(phone, "loader");
mkdirSync(loader, { recursive: true });
const shell = await bundle("phone-loader");
writeFileSync(path.join(loader, "loader.js"), shell.js);
writeFileSync(path.join(loader, "loader.js.br"), brotliCompressSync(shell.js));
writeFileSync(
  path.join(loader, "loader.js.br.sha256"),
  createHash("sha256").update(shell.js).digest("hex"),
);
// The loader is cached immutably. Change its URL whenever its contents change
// so a freshly served invitation cannot accidentally run an older loader.
const loaderRevision = createHash("sha256").update(shell.js).digest("hex").slice(0, 16);
const index = readFileSync(path.join(root, "src/phonelink/loader/index.html"), "utf8");
const loaderRef = 'src="./loader.js"';
if (index.split(loaderRef).length !== 2) throw new Error("Expected one PhoneLink loader script reference");
writeFileSync(path.join(loader, "index.html"), index.replace(loaderRef, `src="./loader.js?rev=${loaderRevision}"`));
copyFileSync(path.join(root, "src/phonelink/loader/manifest.webmanifest"), path.join(loader, "manifest.webmanifest"));
for (const name of ["apple-touch-icon.png", "icon-192.png", "icon-512.png", "icon-maskable-512.png"])
  copyFileSync(path.join(root, "public", name), path.join(loader, name));

const app = path.join(phone, "app");
mkdirSync(app, { recursive: true });
const phoneApp = await bundle("phone-app");
if (!phoneApp.js) throw new Error("PhoneLink app build did not emit an entry module");
writeFileSync(path.join(app, "phone-app.js.gz"), gzipSync(phoneApp.js, { level: 9 }));
for (const file of phoneApp.files) {
  if (file.name === "phone-app.js" || file.name === "out.js" || file.name.endsWith(".css")) continue;
  writeFileSync(path.join(app, file.name), file.data);
}
// Keep one eager stylesheet for older loaders and the current core boot.
writeFileSync(path.join(app, "phone-app.css"), phoneApp.css ?? "");
writeFileSync(path.join(app, "phone-app.css.gz"), gzipSync(phoneApp.css ?? "", { level: 9 }));
rmSync(scratch, { recursive: true });
