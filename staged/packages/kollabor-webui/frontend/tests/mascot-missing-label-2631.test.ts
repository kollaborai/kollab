// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";

const HAT = "local.clay-walker-headwear";
const catalog = (revision: string, items: Record<string, unknown>[]) => ({ catalogRevision: revision, items, errors: [] });
const flatCap = {
  schemaVersion: 1,
  kind: "part",
  id: HAT,
  label: "Flat Cap",
  source: "local",
  revision: "c".repeat(64),
  visual: {},
};
const api = (...reads: unknown[]) =>
  ({ getMascotCatalog: vi.fn(() => Promise.resolve(reads.shift())) }) as unknown as EngineApi;

afterEach(() => {
  localStorage.clear();
  vi.resetModules();
});

describe("names of mascot items that are gone", () => {
  it("use the label this browser last saw, also after a reload", async () => {
    const first = await import("@/components/agents/mascot-catalog");
    const engine = api(catalog("a".repeat(64), [flatCap]), catalog("b".repeat(64), []));
    await first.getMascotCatalog(engine);
    await first.getMascotCatalog(engine, true);
    expect(first.mascotName(HAT)).toBe("Flat Cap");

    vi.resetModules();
    const reloaded = await import("@/components/agents/mascot-catalog");
    expect(reloaded.mascotName(HAT)).toBe("Flat Cap");
  });

  it("fall back to a name made from the id when this browser never saw the item", async () => {
    const { mascotName } = await import("@/components/agents/mascot-catalog");
    expect(mascotName(HAT)).toBe("Clay Walker Headwear");
  });
});
