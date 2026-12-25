import { copyFileSync, cpSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

process.env.KOLLAB_STORE_BUILD = "1";
const { build } = await import("vite");
const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const repoRoot = path.resolve(root, "../../..");
const mobile = path.join(repoRoot, "desktop/mobile");
const outFlag = process.argv.indexOf("--outDir");
const storeRoot = outFlag > 0
  ? path.resolve(root, process.argv[outFlag + 1])
  : path.resolve(process.env.KOLLAB_STORE_OUT ?? mobile);
const scratch = mkdtempSync(path.join(os.tmpdir(), "kollab-store-build-"));
process.chdir(root);

async function bundle(mode) {
  process.env.KOLLAB_PHONE_OUT = scratch;
  await build({ root, mode });
  const files = readdirSync(scratch, { withFileTypes: true });
  const css = files.find((entry) => entry.isFile() && entry.name.endsWith(".css"));
  return {
    js: readFileSync(path.join(scratch, mode === "phone-app" ? "phone-app.js" : "out.js")),
    css: css ? readFileSync(path.join(scratch, css.name)) : Buffer.from(""),
    assets: files.filter((entry) => !entry.isFile() || (entry.name !== (mode === "phone-app" ? "phone-app.js" : "out.js") && entry.name !== css?.name)).map((entry) => entry.name),
  };
}

function compressedAssetSize(directory) {
  if (!statSync(directory).isDirectory()) return gzipSync(readFileSync(directory), { level: 9 }).byteLength;
  return readdirSync(directory, { withFileTypes: true }).reduce((total, entry) => {
    const file = path.join(directory, entry.name);
    return total + (entry.isDirectory()
      ? compressedAssetSize(file)
      : gzipSync(readFileSync(file), { level: 9 }).byteLength);
  }, 0);
}

try {
  mkdirSync(storeRoot, { recursive: true });
  const appDir = path.join(storeRoot, "dist/phonelink/app");
  rmSync(appDir, { recursive: true, force: true });
  mkdirSync(appDir, { recursive: true });
  const app = await bundle("phone-app");
  writeFileSync(path.join(appDir, "phone-app.js"), app.js);
  writeFileSync(path.join(appDir, "phone-app.css"), app.css);
  for (const asset of app.assets) cpSync(path.join(scratch, asset), path.join(appDir, asset), { recursive: true });
  copyFileSync(path.join(root, "src/voice/phone-audio-worklet.js"), path.join(appDir, "phone-audio-worklet.js"));

  const shell = await bundle("phone-loader");
  for (const marker of [
    "Demo — pair your computer to run real agents.",
    "Please check the config reload path and run its focused tests.",
  ]) {
    if (!shell.js.includes(Buffer.from(marker))) {
      throw new Error(`Store phone loader is missing bundled demo content: ${marker}`);
    }
  }
  writeFileSync(path.join(storeRoot, "loader.js"), shell.js);
  copyFileSync(path.join(root, "src/phonelink/loader/manifest.webmanifest"), path.join(storeRoot, "manifest.webmanifest"));
  for (const name of ["apple-touch-icon.png", "icon-192.png", "icon-512.png", "icon-maskable-512.png"])
    copyFileSync(path.join(root, "public", name), path.join(storeRoot, name));

  const compressedBytes =
    gzipSync(app.js, { level: 9 }).byteLength +
    gzipSync(app.css, { level: 9 }).byteLength +
    app.assets.reduce((total, asset) => total + compressedAssetSize(path.join(appDir, asset)), 0);
  console.log(`Store phone app compressed size: ${compressedBytes} bytes (${(compressedBytes / 1024 / 1024).toFixed(2)} MiB)`);
} finally {
  delete process.env.KOLLAB_PHONE_OUT;
  rmSync(scratch, { recursive: true, force: true });
}
