import { describe, expect, it, vi } from "vitest";
import { ApiError, type EngineApi } from "@/api";
import {
  getMascotAssetWithRefresh,
  getMascotCatalog,
  type MascotCatalogSnapshot,
} from "@/components/agents/mascot-catalog";

const REV_A = "a".repeat(64);
const REV_B = "b".repeat(64);
const ITEM_ID = "local.clay-walker";

function response(catalogRevision: string, itemRevision = catalogRevision) {
  return {
    catalogRevision,
    errors: [],
    items: [{
      schemaVersion: 1,
      kind: "character",
      id: ITEM_ID,
      label: "Clay Walker",
      source: "local",
      revision: itemRevision,
      visual: { format: "gltf", model: "body.glb" },
      assets: { model: "/model", poster: "/poster" },
    }],
  };
}

function mockApi(read: () => Promise<unknown> = async () => response(REV_A)) {
  return {
    getMascotCatalog: vi.fn(read),
    getMascotAsset: vi.fn(async () => new Blob(["asset"])),
  } as unknown as EngineApi & {
    getMascotCatalog: ReturnType<typeof vi.fn>;
    getMascotAsset: ReturnType<typeof vi.fn>;
  };
}

function notFound() {
  return new ApiError("Mascot asset unavailable", 404, { detail: "Mascot asset unavailable" });
}

describe("issue 1674 stale mascot assets", () => {
  it("refreshes once after a revision 404 and retries the same item and role", async () => {
    const api = mockApi();
    const snapshot = await getMascotCatalog(api);
    api.getMascotCatalog.mockResolvedValue(response(REV_B));
    api.getMascotAsset.mockRejectedValueOnce(notFound()).mockResolvedValue(new Blob(["fresh poster"]));
    const refresh = vi.fn(() => getMascotCatalog(api, true));

    const blob = await getMascotAssetWithRefresh(api, snapshot, snapshot.items[0].manifest, "poster", refresh);

    expect(await blob.text()).toBe("fresh poster");
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(api.getMascotCatalog).toHaveBeenCalledTimes(2);
    expect(api.getMascotAsset.mock.calls).toEqual([
      [ITEM_ID, REV_A, "poster"],
      [ITEM_ID, REV_B, "poster"],
    ]);
  });

  it("coalesces concurrent stale asset refreshes for one EngineApi", async () => {
    const api = mockApi();
    const snapshot = await getMascotCatalog(api);
    let finishRefresh!: (value: unknown) => void;
    const refreshed = new Promise((resolve) => { finishRefresh = resolve; });
    api.getMascotCatalog.mockImplementation(() => refreshed);
    api.getMascotAsset.mockImplementation(async (_id, revision, role) => {
      if (revision === REV_A) throw notFound();
      return new Blob([role]);
    });

    let refreshCalls = 0;
    let bothRefreshes!: () => void;
    const both = new Promise<void>((resolve) => { bothRefreshes = resolve; });
    const refresh = vi.fn(() => {
      refreshCalls += 1;
      if (refreshCalls === 2) bothRefreshes();
      return getMascotCatalog(api, true);
    });
    const pending = Promise.all([
      getMascotAssetWithRefresh(api, snapshot, snapshot.items[0].manifest, "model", refresh),
      getMascotAssetWithRefresh(api, snapshot, snapshot.items[0].manifest, "poster", refresh),
    ]);
    await both;
    expect(api.getMascotCatalog).toHaveBeenCalledTimes(2); // initial read + one shared refresh
    finishRefresh(response(REV_B));
    const blobs = await pending;

    expect(await Promise.all(blobs.map((blob) => blob.text()))).toEqual(["model", "poster"]);
    expect(refresh).toHaveBeenCalledTimes(2);
    expect(api.getMascotAsset).toHaveBeenCalledTimes(4);
  });

  it("does not retry when refresh fails, and stops after a second 404", async () => {
    const api = mockApi();
    const snapshot = await getMascotCatalog(api);
    const refreshFailure = new Error("catalog offline");
    api.getMascotCatalog.mockRejectedValue(refreshFailure);
    api.getMascotAsset.mockRejectedValue(notFound());
    const refresh = vi.fn(() => getMascotCatalog(api, true));

    await expect(getMascotAssetWithRefresh(api, snapshot, snapshot.items[0].manifest, "model", refresh)).rejects.toBe(refreshFailure);
    expect(api.getMascotAsset).toHaveBeenCalledTimes(1);
    expect(api.getMascotCatalog).toHaveBeenCalledTimes(2);

    api.getMascotCatalog.mockResolvedValue(response(REV_B));
    api.getMascotAsset.mockClear();
    const newer = await getMascotCatalog(api, true);
    api.getMascotAsset.mockRejectedValue(notFound());
    await expect(getMascotAssetWithRefresh(api, newer, newer.items[0].manifest, "model", refresh)).rejects.toMatchObject({ status: 404 });
    expect(api.getMascotAsset).toHaveBeenCalledTimes(2);
    expect(api.getMascotCatalog).toHaveBeenCalledTimes(4);
  });

  it("keeps refresh and asset caches isolated when the active engine changes", async () => {
    const apiA = mockApi();
    const apiB = mockApi(async () => response("c".repeat(64)));
    const snapshotA = await getMascotCatalog(apiA);
    const snapshotB = await getMascotCatalog(apiB);
    apiA.getMascotCatalog.mockResolvedValue(response(REV_B));
    apiA.getMascotAsset.mockRejectedValueOnce(notFound()).mockResolvedValue(new Blob(["engine A"]));
    const refreshA = vi.fn(() => getMascotCatalog(apiA, true));

    const blob = await getMascotAssetWithRefresh(apiA, snapshotA, snapshotA.items[0].manifest, "model", refreshA);

    expect(await blob.text()).toBe("engine A");
    expect(refreshA).toHaveBeenCalledTimes(1);
    expect(await getMascotCatalog(apiB)).toBe(snapshotB);
    expect(apiB.getMascotCatalog).toHaveBeenCalledTimes(1);
    expect(apiB.getMascotAsset).not.toHaveBeenCalled();
  });
});
