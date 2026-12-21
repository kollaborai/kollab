import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const source = readFileSync(resolve(__dirname, "../src/components/panels/VersionsSection.tsx"), "utf8");

describe("Versions section follows the design (#1676)", () => {
  it("sits under the system card with the design's spacing", () => {
    expect(source).toContain('<section aria-label="Versions" className="grid gap-2 pt-1">');
  });

  it("shows version values in the design's small monospace", () => {
    expect(source).toContain('className="font-mono text-xs break-all"');
  });
});
