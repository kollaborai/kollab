import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const source = (path: string) =>
  readFileSync(resolve(import.meta.dirname, "../src", path), "utf8");

describe("built-in PR Chain removal", () => {
  it("removes the dialog, API, and sidebar entry points", () => {
    expect(existsSync(resolve(import.meta.dirname, "../src/components/pr-chain"))).toBe(false);
    expect(source("App.tsx")).not.toContain("PrChainDialog");
    expect(source("App.tsx")).not.toContain("onPrChain");
    expect(source("api.ts")).not.toContain("PrChainSnapshot");
    expect(source("api.ts")).not.toContain("getPrChain");
    expect(source("components/shell/AppSidebar.tsx")).not.toContain("onPrChain");
    expect(source("components/shell/AppSidebar.tsx")).not.toContain('tooltip="PR Chain"');
  });
});
