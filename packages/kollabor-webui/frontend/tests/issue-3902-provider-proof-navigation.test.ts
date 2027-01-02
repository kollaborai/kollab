import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const proofPath = fileURLToPath(new URL("./acceptance/issue-3902-provider-proof.browser.mjs", import.meta.url));
const proof = readFileSync(proofPath, "utf8");

test("provider browser proof keeps one fixture page for all viewport checks", () => {
  const viewportLoop = proof.indexOf("for (const width of [390, 820, 1440])");
  const navigation = proof.indexOf("page.goto(");
  assert.ok(viewportLoop >= 0, "the proof must cover all three viewport widths");
  assert.ok(navigation >= 0 && navigation < viewportLoop, "load the fixture once before viewport checks");
  assert.equal(proof.slice(viewportLoop).includes("page.goto("), false, "viewport checks must not reload the fixture");
});
