import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("browser proof mode does not scan Node test suites", () => {
  const config = readFileSync(new URL("../vite.config.ts", import.meta.url), "utf8");
  assert.match(config, /mode === "test"[\s\S]{0,500}nodeTestSuites\(frontendDir\)/);
});

test("the queue edit proof skips the shared harness's optimizer wait", () => {
  const harness = readFileSync(new URL("./acceptance/chat-store-browser.mjs", import.meta.url), "utf8");
  const proof = readFileSync(new URL("./issue-2166-queue-edit.browser-proof.mjs", import.meta.url), "utf8");
  assert.equal(/if \(waitForOptimizer\) await vite\.environments\.client\.depsOptimizer\?\.scanProcessing/.test(harness), true);
  assert.equal(/openChatStoreHarness\("issue-2166-queue-edit", \{ waitForOptimizer: false \}\)/.test(proof), true);
});
