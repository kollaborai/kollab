import { describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { getMascotCatalog } from "@/components/agents/mascot-catalog";

const OLD = "a".repeat(64);
const NEW = "b".repeat(64);
const snapshot = (revision: string) => ({ catalogRevision: revision, items: [], errors: [] });

describe("mascot catalog refresh order", () => {
  it("a refresh asks again after a read that was already in flight, so a change it follows shows", async () => {
    let finishOld!: (value: unknown) => void;
    const reads: Promise<unknown>[] = [
      new Promise((resolve) => { finishOld = resolve; }),
      Promise.resolve(snapshot(NEW)),
    ];
    const api = { getMascotCatalog: vi.fn(() => reads.shift()) } as unknown as EngineApi & {
      getMascotCatalog: ReturnType<typeof vi.fn>;
    };

    const startup = getMascotCatalog(api);
    const afterAdd = getMascotCatalog(api, true);
    finishOld(snapshot(OLD));

    expect((await startup).revision).toBe(OLD);
    expect((await afterAdd).revision).toBe(NEW);
    expect((await getMascotCatalog(api)).revision).toBe(NEW);
    expect(api.getMascotCatalog).toHaveBeenCalledTimes(2);
  });
});
