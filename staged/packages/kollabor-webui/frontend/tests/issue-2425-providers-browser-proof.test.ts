import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const proof = readFileSync(new URL("./providers-area-2330-browser-acceptance.mjs", import.meta.url), "utf8");

it("includes the Providers proof fixture in Vite dependency discovery", () => {
  expect(proof).toMatch(/optimizeDeps:\s*\{\s*entries:\s*\["tests\/providers-area-2330\.fixture\.tsx"\]\s*\}/);
});

it("waits for the fixture instead of Vite's cold module graph", () => {
  expect(proof).toMatch(/page\.goto\([\s\S]*waitUntil: "commit"/);
  expect(proof).toMatch(/page\.waitForFunction\([\s\S]*?timeout: 90_000/);
});
