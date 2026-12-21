import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const proof = readFileSync(new URL("./issue-2105-model-choices-browser-acceptance.mjs", import.meta.url), "utf8");

it("loads Vite without writing its bundled config under node_modules", () => {
  expect(proof).toMatch(/openVite\(\{\s*configLoader: "runner"/);
});

it("pre-discovers the app entry dependencies", () => {
  expect(proof).toMatch(/optimizeDeps:\s*\{\s*entries: \["index\.html"\]\s*\}/);
});

it("does not wait for the cold application module graph during navigation", () => {
  expect(proof).toMatch(/page\.goto\(baseUrl,\s*\{\s*waitUntil: "commit",\s*timeout: 90_000\s*\}\)/);
  expect(proof).toMatch(/waitForFunction\([\s\S]*?timeout: 90_000/);
});
