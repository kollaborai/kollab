import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("browser proof mode does not scan Node test suites", () => {
  const config = readFileSync(new URL("../vite.config.ts", import.meta.url), "utf8");
  assert.match(config, /mode === "test"[\s\S]{0,500}nodeTestSuites\(frontendDir\)/);
});
