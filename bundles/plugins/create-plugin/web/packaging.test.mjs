import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const pluginRoot = fileURLToPath(new URL("..", import.meta.url));
const manifest = JSON.parse(
  readFileSync(new URL("../kollab-plugin.json", import.meta.url), "utf8")
);

test("Create Plugin is a bundled built-in whose menu opens its gallery page", () => {
  assert.equal(manifest.builtin, true);
  assert.equal(manifest.id, "create-plugin");
  assert.equal(manifest.web.entry, "web/dist/index.js");
  assert.equal(manifest.web.style, "web/dist/index.css");
  assert.ok(existsSync(new URL("./index.mjs", import.meta.url)));
  assert.ok(existsSync(new URL("./vite.config.mjs", import.meta.url)));
  assert.equal(manifest.engine, "python/creator_engine.py:make_router");
  assert.deepEqual(manifest.uses, ["agents", "files:the text files in the folder you pick"]);
  assert.equal(manifest.uses.includes("agents:unattended"), false);
  assert.ok(existsSync(path.join(pluginRoot, "python", "creator_engine.py")));

  const menu = manifest.contributes.menu.find(({ id }) => id === "workspace-menu");
  assert.ok(menu);
  assert.equal(menu.open?.page, "workspace");
  assert.ok(manifest.contributes.pages.some(({ id }) => id === menu.open.page));
});
