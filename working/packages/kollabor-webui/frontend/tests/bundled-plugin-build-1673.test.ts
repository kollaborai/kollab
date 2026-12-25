import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { buildBundledPluginAssets } from "../scripts/build-bundled-plugins.mjs";

test("bundled plugin build accepts linked frontend node_modules", async () => {
  const temporary = mkdtempSync(path.join(tmpdir(), "kollab-plugin-build-1673-"));
  try {
    const pluginRoot = path.join(temporary, "plugins");
    const webRoot = path.join(pluginRoot, "sample", "web");
    const modulesTarget = path.join(temporary, "frontend-node-modules");
    const modulesLink = path.join(temporary, "node_modules");
    mkdirSync(webRoot, { recursive: true });
    mkdirSync(modulesTarget);
    writeFileSync(path.join(pluginRoot, "sample", "kollab-plugin.json"), JSON.stringify({ id: "sample", builtin: true }));
    writeFileSync(path.join(webRoot, "vite.config.mjs"), "export default {};\n");
    symlinkSync(modulesTarget, modulesLink, process.platform === "win32" ? "junction" : "dir");

    const built = await buildBundledPluginAssets({
      pluginRoot,
      outDir: path.join(temporary, "dist"),
      toolchainNodeModules: modulesLink,
      build: async () => undefined,
    });

    assert.deepEqual(built, ["sample"]);
  } finally {
    rmSync(temporary, { recursive: true, force: true });
  }
});
