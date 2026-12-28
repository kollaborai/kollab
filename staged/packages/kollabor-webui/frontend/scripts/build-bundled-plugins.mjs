import {
  cpSync,
  existsSync,
  lstatSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  statSync,
  symlinkSync,
} from "node:fs";
import os from "node:os";
import path from "node:path";

const PLUGIN_ID = /^[a-z0-9][a-z0-9_-]{0,39}$/;

function noSymlinks(sourceRoot, candidate) {
  if (lstatSync(candidate).isSymbolicLink()) {
    throw new Error(`Built-in plugin source must not contain symlinks: ${path.relative(sourceRoot, candidate)}`);
  }
  return true;
}

/** Build built-in plugin web packages with the frontend's installed Vite toolchain. */
export async function buildBundledPluginAssets({
  pluginRoot,
  outDir,
  toolchainNodeModules,
  build,
}) {
  const sourceRoot = path.resolve(pluginRoot);
  if (!existsSync(sourceRoot)) return [];
  if (lstatSync(sourceRoot).isSymbolicLink() || !lstatSync(sourceRoot).isDirectory()) {
    throw new Error("Bundled plugin root must be a real directory");
  }
  const nodeModules = path.resolve(toolchainNodeModules);
  if (!existsSync(nodeModules) || !statSync(nodeModules).isDirectory()) {
    throw new Error("Frontend node_modules are required to build bundled plugin assets");
  }
  if (typeof build !== "function") throw new TypeError("A Vite build function is required");

  const built = [];
  const plugins = readdirSync(sourceRoot, { withFileTypes: true }).sort((a, b) =>
    a.name.localeCompare(b.name),
  );
  for (const entry of plugins) {
    if (!entry.isDirectory()) continue;
    const packageRoot = path.join(sourceRoot, entry.name);
    const manifestPath = path.join(packageRoot, "kollab-plugin.json");
    if (!existsSync(manifestPath)) continue;
    noSymlinks(packageRoot, manifestPath);
    const manifest = JSON.parse(readFileSync(manifestPath, "utf8"));
    if (!manifest || typeof manifest !== "object" || Array.isArray(manifest)) {
      throw new Error(`Bundled plugin manifest is invalid: ${entry.name}`);
    }
    if (Object.hasOwn(manifest, "builtin") && typeof manifest.builtin !== "boolean") {
      throw new Error(`Bundled plugin builtin flag is invalid: ${entry.name}`);
    }
    if (manifest.builtin !== true) continue;

    const pluginId = manifest.id;
    if (typeof pluginId !== "string" || !PLUGIN_ID.test(pluginId) || pluginId !== entry.name) {
      throw new Error(`Bundled plugin id is invalid: ${entry.name}`);
    }
    const webRoot = path.join(packageRoot, "web");
    const configFile = path.join(webRoot, "vite.config.mjs");
    if (!existsSync(configFile)) continue;
    noSymlinks(packageRoot, configFile);

    const scratch = mkdtempSync(path.join(os.tmpdir(), "kollab-plugin-vite-"));
    try {
      const scratchPackage = path.join(scratch, pluginId);
      cpSync(packageRoot, scratchPackage, {
        recursive: true,
        filter(source) {
          const relative = path.relative(packageRoot, source);
          const parts = relative.split(path.sep);
          if (parts.includes("node_modules")) return false;
          if (parts[0] === "web" && parts[1] === "dist") return false;
          return noSymlinks(packageRoot, source);
        },
      });
      const scratchWeb = path.join(scratchPackage, "web");
      const scratchConfig = path.join(scratchWeb, "vite.config.mjs");
      symlinkSync(nodeModules, path.join(scratchWeb, "node_modules"), process.platform === "win32" ? "junction" : "dir");
      await build({
        root: scratchWeb,
        configFile: scratchConfig,
        configLoader: "native",
        build: {
          outDir: path.resolve(outDir, "bundled-plugins", pluginId),
          emptyOutDir: true,
        },
      });
      built.push(pluginId);
    } finally {
      rmSync(scratch, { recursive: true, force: true });
    }
  }
  return built;
}
