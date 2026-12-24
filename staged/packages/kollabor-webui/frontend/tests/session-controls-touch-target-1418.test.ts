import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const appSource = readFileSync(
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/App.tsx"),
  "utf8",
);

describe("Session Controls touch target (#1418)", () => {
  it("keeps the compact chat header button at least 44px high on coarse pointers", () => {
    const button = /aria-label="Session Controls"[\s\S]*?className="([^"]+)"/.exec(appSource);
    expect(button?.[1]).toContain("pointer-coarse:min-h-11");
  });
});
