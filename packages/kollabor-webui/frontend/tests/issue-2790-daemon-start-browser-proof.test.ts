import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const proof = readFileSync(new URL("./issue-2790-daemon-start.browser.mjs", import.meta.url), "utf8");

it("pre-discovers the app entry before opening the Session settings proof", () => {
  expect(proof).toMatch(/openVite\(\{\s*configLoader: "runner",\s*optimizeDeps:\s*\{\s*entries: \["index\.html"\]\s*\},\s*\}\)/);
});
