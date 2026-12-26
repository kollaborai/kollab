import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("browser proof mode does not scan Node test suites", () => {
  const config = readFileSync(new URL("../vite.config.ts", import.meta.url), "utf8");
  assert.match(config, /mode === "test"[\s\S]{0,500}nodeTestSuites\(frontendDir\)/);
});

test("browser proof startup does not wait for dependency discovery", () => {
  const harness = readFileSync(new URL("./acceptance/chat-store-browser.mjs", import.meta.url), "utf8");
  assert.equal(harness.includes("await vite.environments.client.depsOptimizer?.scanProcessing"), false);
});
