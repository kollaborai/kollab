import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const proof = readFileSync(new URL("./issue-3777.browser-proof.mjs", import.meta.url), "utf8");

describe("managed adapter install browser proof (#3777)", () => {
  it("waits for the fixture instead of Vite's cold module graph", () => {
    expect(proof).toMatch(/page\.goto\([\s\S]*waitUntil: "commit"/);
    expect(proof).toMatch(/page\.waitForFunction\([\s\S]*window\.failInstall[\s\S]*timeout: 90_000/);
  });

  it("selects the provider at every proof width before checking its connection", () => {
    const loop = proof.slice(proof.indexOf("for (const width"), proof.indexOf('name: "Install"'));
    expect(loop.indexOf("Claude Code")).toBeGreaterThan(-1);
    expect(loop.indexOf("Check Connection")).toBeGreaterThan(loop.indexOf("Claude Code"));
    expect(loop).not.toMatch(/if \(width < 768\)/);
  });
});
