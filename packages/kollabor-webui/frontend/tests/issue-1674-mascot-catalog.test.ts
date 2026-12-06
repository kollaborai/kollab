import { describe, expect, it, vi } from "vitest";
import type { EngineApi, GemAppearance } from "@/api";
import engineCatalogResponse from "./fixtures/issue-1674-engine-catalog-response.json";
import clayManifest from "../../../../bundles/mascots/examples/clay-walker/local.clay-walker.json";
import clayHeadwear from "../../../../bundles/mascots/examples/clay-walker/local.clay-walker-headwear.json";
import {
  getMascotAsset,
  getMascotCatalog,
  isMascotPartCompatible,
  resolveMascotSelection,
  MascotCatalogChangedError,
  type MascotCatalogSnapshot,
} from "@/components/agents/mascot-catalog";
import { projectMascotHostSelection } from "@/components/mascots/catalog-projection";

const REV_A = "a".repeat(64);
const REV_B = "b".repeat(64);
const REV_C = "c".repeat(64);
const CHARACTER_ID = "local.clay-walker";

function character(revision = REV_A) {
  return {
    schemaVersion: 1,
    kind: "character",
    id: CHARACTER_ID,
    label: "Clay Walker",
    source: "local",
    revision,
    poster: "poster.png",
    assets: { model: "/model", poster: "/poster" },
    visual: { format: "gltf", model: "body.glb", frame: { center: [0, 0, 0], size: [1, 1, 1] }, activities: { idle: { clip: "Idle", loop: true } } },
    slots: {
      headwear: { profile: "clay.head.v1", format: "mesh3d", anchor: "Head" },
      eyewear: { profile: "clay.face.v1", format: "overlay2d", anchor: "Face", layer: "front" },
    },
  };
}

function part(
  id: string,
  slot: string,
  profile: string,
  format: string,
  revision = REV_B,
) {
  return {
    schemaVersion: 1,
    kind: "part",
    id,
    label: id,
    source: "local",
    revision,
    slot,
    profile,
    ...(format === "mesh3d" || format === "skinnedMesh3d" ? { assets: { model: "/model" } } : {}),
    visual: format === "overlay2d" ? { format, poses: { default: [] } } : format === "coat" ? { format, preset: "natural" } : { format, model: `${id}.glb` },
  };
}

function payload(revision = REV_A) {
  return {
    catalogRevision: revision,
    items: [
      character(),
      part("local.clay-cap", "headwear", "clay.head.v1", "mesh3d"),
      part("local.clay-glasses", "eyewear", "clay.face.v1", "overlay2d", REV_C),
      part("local.wrong-cap", "headwear", "other.head.v1", "mesh3d", REV_C),
      part("local.wrong-format-cap", "headwear", "clay.head.v1", "overlay2d", REV_C),
      part("local.gem-hat", "headwear", "gem.crown.v1", "overlay2d", REV_C),
      part("local.gem-coat", "hair", "gem.coat.v1", "coat", REV_C),
    ],
    errors: [],
  };
}

function mockApi(read: () => Promise<unknown> = async () => payload()) {
  return {
    getMascotCatalog: vi.fn(read),
    getMascotAsset: vi.fn(async () => new Blob(["asset"])),
  } as unknown as EngineApi & {
    getMascotCatalog: ReturnType<typeof vi.fn>;
    getMascotAsset: ReturnType<typeof vi.fn>;
  };
}

async function catalog(read?: () => Promise<unknown>): Promise<{ api: ReturnType<typeof mockApi>; snapshot: MascotCatalogSnapshot }> {
  const api = mockApi(read);
  return { api, snapshot: await getMascotCatalog(api) };
}

function savedLook(value: unknown, partsByCharacter?: Record<string, Record<string, string | null>>): GemAppearance {
  return {
    gems: {
      lapis: {
        avatar: value,
        ...(partsByCharacter ? { partsByCharacter } : {}),
      },
    },
  } as unknown as GemAppearance;
}

describe("issue 1674 mascot catalog and selection", () => {
  it("consumes the exact frozen engine response and exposes its character and asset roles", async () => {
    const api = mockApi(async () => engineCatalogResponse);
    const snapshot = await getMascotCatalog(api);
    expect(snapshot.revision).toBe(engineCatalogResponse.catalogRevision);
    expect(snapshot.items.map((item) => item.id)).toEqual([
      "local.clay-walker",
      "local.clay-walker-headwear",
      "local.hamburger-hat",
    ]);

    const clay = snapshot.items.find((item) => item.id === CHARACTER_ID)!;
    expect(clay.manifest.source).toBe("local");
    await getMascotAsset(api, snapshot, clay.manifest, "model");
    await getMascotAsset(api, snapshot, clay.manifest, "poster");
    expect(api.getMascotAsset).toHaveBeenNthCalledWith(1, CHARACTER_ID, clay.revision, "model");
    expect(api.getMascotAsset).toHaveBeenNthCalledWith(2, CHARACTER_ID, clay.revision, "poster");

    const selected = resolveMascotSelection({
      snapshot,
      appearance: savedLook(
        { kind: "mascot", id: CHARACTER_ID },
        { [CHARACTER_ID]: { headwear: "local.hamburger-hat" } },
      ),
      lookKey: "lapis",
    });
    expect(selected.hostData?.character.id).toBe(CHARACTER_ID);
    expect(selected.parts.headwear).toEqual({ status: "incompatible", id: "local.hamburger-hat" });
    expect(selected.hostData?.parts).toEqual({});
  });

  it("accepts the engine's bundled source vocabulary", async () => {
    const response = structuredClone(engineCatalogResponse);
    response.items[0].source = "bundled";
    const { snapshot } = await catalog(async () => response);
    expect(snapshot.items[0].manifest.source).toBe("bundled");
  });

  it("coalesces catalog reads per EngineApi and keeps API instances isolated", async () => {
    let finish!: (value: unknown) => void;
    const firstApi = mockApi(() => new Promise((resolve) => { finish = resolve; }));
    const one = getMascotCatalog(firstApi);
    const sameFlight = getMascotCatalog(firstApi, true);
    expect(firstApi.getMascotCatalog).toHaveBeenCalledTimes(1);
    finish(payload());
    const [first, coalesced] = await Promise.all([one, sameFlight]);
    expect(coalesced).toBe(first);

    const secondApi = mockApi();
    const second = await getMascotCatalog(secondApi);
    expect(secondApi.getMascotCatalog).toHaveBeenCalledTimes(1);
    expect(second).not.toBe(first);
  });

  it("caches assets by API, catalog revision, item revision, and role; rejects stale revisions", async () => {
    let current = payload(REV_A);
    const api = mockApi(async () => current);
    const first = await getMascotCatalog(api);
    const cap = first.items.find((item) => item.id === "local.clay-cap")!;
    const a = getMascotAsset(api, first, cap.manifest, "model");
    const b = getMascotAsset(api, first, cap.manifest, "model");
    expect(api.getMascotAsset).toHaveBeenCalledTimes(1);
    expect(await a).toBe(await b);

    current = payload(REV_C);
    const refreshed = await getMascotCatalog(api, true);
    expect(refreshed.revision).toBe(REV_C);
    await expect(getMascotAsset(api, first, cap.manifest, "model")).rejects.toThrow("catalog changed");
    const updatedCap = refreshed.items.find((item) => item.id === "local.clay-cap")!;
    await getMascotAsset(api, refreshed, updatedCap.manifest, "model");
    expect(api.getMascotAsset).toHaveBeenCalledTimes(2);
  });

  it("loads the poster through EngineApi and rejects entries outside the current catalog", async () => {
    const { api, snapshot } = await catalog();
    const clay = snapshot.items.find((item) => item.id === CHARACTER_ID)!;
    await getMascotAsset(api, snapshot, clay.manifest, "poster");
    expect(api.getMascotAsset).toHaveBeenCalledWith(CHARACTER_ID, REV_A, "poster");
    await expect(getMascotAsset(api, snapshot, { ...clay.manifest, revision: REV_B }, "poster")).rejects.toThrow("catalog changed");
  });

  it("projects the released Clay character and headwear to the typed host and fetches model bytes", async () => {
    const response = {
      catalogRevision: REV_A,
      errors: [],
      items: [
        { ...clayManifest, source: "local", revision: REV_A, assets: { model: "/clay-model", poster: "/clay-poster" } },
        { ...clayHeadwear, source: "local", revision: REV_B, assets: { model: "/clay-headwear" } },
      ],
    };
    const api = mockApi(async () => response);
    const snapshot = await getMascotCatalog(api);
    const selection = resolveMascotSelection({
      snapshot,
      appearance: savedLook(
        { kind: "mascot", id: "local.clay-walker" },
        { "local.clay-walker": { headwear: "local.clay-walker-headwear" } },
      ),
      lookKey: "lapis",
    });
    const projected = projectMascotHostSelection(api, snapshot, selection, {
      activity: "idle",
      viewport: { width: 128, height: 128, devicePixelRatio: 1 },
      presentation: { live: true, reducedMotion: false },
    });

    expect(projected?.input.appearance.character).toMatchObject({ id: "local.clay-walker", visual: { format: "gltf" } });
    expect(projected?.input.appearance.parts?.headwear).toMatchObject({ id: "local.clay-walker-headwear", slot: "headwear", visual: { format: "mesh3d", model: "headwear.glb" } });
    expect(projected?.input.appearance.character.slots?.headwear).toMatchObject({ anchor: "Headwear", format: "mesh3d" });
    const model = await projected!.loadAsset(projected!.input.appearance.character, "model");
    expect(model).toBeInstanceOf(ArrayBuffer);
    expect(new TextDecoder().decode(model as ArrayBuffer)).toBe("asset");
    expect(api.getMascotAsset).toHaveBeenCalledWith("local.clay-walker", REV_A, "model");
  });

  it("cancels a projected host asset completion when the catalog refreshes", async () => {
    let current = payload(REV_A);
    let finishAsset!: (value: Blob) => void;
    const api = mockApi(async () => current);
    api.getMascotAsset.mockImplementation(() => new Promise((resolve) => { finishAsset = resolve; }));
    const snapshot = await getMascotCatalog(api);
    const selection = resolveMascotSelection({
      snapshot,
      appearance: savedLook({ kind: "mascot", id: CHARACTER_ID }),
      lookKey: "lapis",
    });
    const projected = projectMascotHostSelection(api, snapshot, selection, {
      activity: "idle",
      viewport: { width: 128, height: 128 },
      presentation: { live: true, reducedMotion: false },
    })!;
    const flight = projected.loadAsset(projected.input.appearance.character, "model");

    current = payload(REV_C);
    await getMascotCatalog(api, true);
    finishAsset(new Blob(["old catalog bytes"]));
    await expect(flight).rejects.toBeInstanceOf(MascotCatalogChangedError);
  });

  it("rejects an asset flight that completes after refresh changes the catalog revision", async () => {
    let current = payload(REV_A);
    let finishAsset!: (blob: Blob) => void;
    const api = mockApi(async () => current);
    api.getMascotAsset.mockImplementation(() => new Promise((resolve) => { finishAsset = resolve; }));
    const first = await getMascotCatalog(api);
    const cap = first.items.find((item) => item.id === "local.clay-cap")!;
    const inFlight = getMascotAsset(api, first, cap.manifest, "model");

    current = payload(REV_C);
    await getMascotCatalog(api, true);
    finishAsset(new Blob(["stale"]));
    await expect(inFlight).rejects.toThrow("catalog changed");
  });

  it("rejects malformed catalog envelopes and duplicate IDs", async () => {
    const invalidRevision = mockApi(async () => ({ ...payload(), catalogRevision: "stale" }));
    await expect(getMascotCatalog(invalidRevision)).rejects.toThrow("invalid mascot catalog");
    const oldEnvelope = mockApi(async () => ({ revision: REV_A, items: [], errors: [] }));
    await expect(getMascotCatalog(oldEnvelope)).rejects.toThrow("invalid mascot catalog");
    const wrongSource = payload();
    wrongSource.items[0].source = "builtin";
    await expect(getMascotCatalog(mockApi(async () => wrongSource))).rejects.toThrow("invalid mascot catalog");
    const duplicate = payload();
    duplicate.items.push(duplicate.items[1]);
    await expect(getMascotCatalog(mockApi(async () => duplicate))).rejects.toThrow("invalid mascot catalog");
  });

  it("matches character slot, profile, and format exactly and applies gem profiles", async () => {
    const { snapshot } = await catalog();
    const clay = snapshot.items.find((item) => item.id === CHARACTER_ID)!.manifest;
    const cap = snapshot.items.find((item) => item.id === "local.clay-cap")!.manifest;
    const wrong = snapshot.items.find((item) => item.id === "local.wrong-cap")!.manifest;
    const wrongFormat = snapshot.items.find((item) => item.id === "local.wrong-format-cap")!.manifest;
    const gemHat = snapshot.items.find((item) => item.id === "local.gem-hat")!.manifest;
    const gemCoat = snapshot.items.find((item) => item.id === "local.gem-coat")!.manifest;
    expect(isMascotPartCompatible(clay, cap)).toBe(true);
    expect(isMascotPartCompatible(clay, wrong)).toBe(false);
    expect(isMascotPartCompatible(clay, wrongFormat)).toBe(false);
    expect(isMascotPartCompatible({ kind: "character", id: "kollab.gem" }, gemHat)).toBe(true);
    expect(isMascotPartCompatible({ kind: "character", id: "kollab.gem" }, gemCoat)).toBe(true);
    expect(isMascotPartCompatible({ kind: "character", id: "kollab.gem" }, cap)).toBe(false);
    expect(isMascotPartCompatible({ kind: "character", id: "kollab.gem" }, { ...gemCoat, slot: "coat" })).toBe(false);
  });

  it("falls through a missing saved character to the roster default and reports the missing ID", async () => {
    const { snapshot } = await catalog();
    const result = resolveMascotSelection({
      snapshot,
      appearance: savedLook({ kind: "mascot", id: "local.removed-character" }),
      lookKey: "lapis",
      rosterAvatar: { kind: "mascot", id: CHARACTER_ID },
    });
    expect(result.avatar).toEqual({ kind: "mascot", id: CHARACTER_ID });
    expect(result.source).toBe("roster");
    expect(result.unavailableBases).toEqual([{ source: "saved", id: "local.removed-character" }]);
    expect(result.hostData?.character.id).toBe(CHARACTER_ID);
    expect(result.parts.headwear).toEqual({ status: "default" });
  });

  it("keeps explicit saved gem ahead of roster default and resolves compatible gem parts", async () => {
    const { snapshot } = await catalog();
    const result = resolveMascotSelection({
      snapshot,
      appearance: savedLook(
        { kind: "gem" },
        { "kollab.gem": { headwear: "local.gem-hat", clothing: "local.gem-hat" } },
      ),
      lookKey: "lapis",
      rosterAvatar: { kind: "mascot", id: CHARACTER_ID },
    });
    expect(result.avatar).toEqual({ kind: "gem" });
    expect(result.source).toBe("saved");
    expect(result.parts.headwear).toEqual({ status: "selected", id: "local.gem-hat", manifest: expect.objectContaining({ id: "local.gem-hat" }) });
    expect(result.parts.clothing).toEqual({ status: "incompatible", id: "local.gem-hat" });
    expect(result.compatibleParts.headwear.map((item) => item.id)).toEqual(["local.gem-hat"]);
    expect(result.compatibleParts.hair.map((item) => item.id)).toEqual(["local.gem-coat"]);
    expect(result.compatibleParts.coat).toBeUndefined();
  });

  it("uses the roster default when no saved base exists, then falls back to gem", async () => {
    const { snapshot } = await catalog();
    const roster = resolveMascotSelection({ snapshot, appearance: null, lookKey: "lapis", rosterAvatar: { kind: "mascot", id: CHARACTER_ID } });
    expect(roster.avatar).toEqual({ kind: "mascot", id: CHARACTER_ID });
    expect(roster.source).toBe("roster");

    const gem = resolveMascotSelection({ snapshot, appearance: null, lookKey: "lapis" });
    expect(gem.avatar).toEqual({ kind: "gem" });
    expect(gem.source).toBe("gem");
  });

  it("scopes saved parts by look key and distinguishes missing IDs from explicit None", async () => {
    const { snapshot } = await catalog();
    const appearance = {
      gems: {
        lapis: {
          avatar: { kind: "mascot", id: CHARACTER_ID },
          partsByCharacter: { [CHARACTER_ID]: { headwear: "local.clay-cap", eyewear: "local.removed-glasses" } },
        },
        "lapis@remote": {
          avatar: { kind: "mascot", id: CHARACTER_ID },
          partsByCharacter: { [CHARACTER_ID]: { headwear: null } },
        },
      },
    } as unknown as GemAppearance;
    const local = resolveMascotSelection({ snapshot, appearance, lookKey: "lapis" });
    expect(local.parts.headwear).toEqual({ status: "selected", id: "local.clay-cap", manifest: expect.objectContaining({ id: "local.clay-cap" }) });
    expect(local.parts.eyewear).toEqual({ status: "missing", id: "local.removed-glasses" });
    expect(local.hostData?.parts.headwear.id).toBe("local.clay-cap");

    const remote = resolveMascotSelection({ snapshot, appearance, lookKey: "lapis@remote" });
    expect(remote.parts.headwear).toEqual({ status: "none" });
    expect(remote.hostData?.parts).toEqual({});
  });

  it("uses preview, then saved, then roster, then gem for base selection", async () => {
    const { snapshot } = await catalog();
    const preview = resolveMascotSelection({
      snapshot,
      appearance: savedLook({ kind: "gem" }),
      lookKey: "lapis",
      previewAvatar: { kind: "mascot", id: CHARACTER_ID },
      rosterAvatar: { kind: "initials" },
    });
    expect(preview.source).toBe("preview");
    expect(preview.avatar).toEqual({ kind: "mascot", id: CHARACTER_ID });

    const saved = resolveMascotSelection({ snapshot, appearance: savedLook({ kind: "gem" }), lookKey: "lapis", rosterAvatar: { kind: "initials" } });
    expect(saved.source).toBe("saved");
    expect(saved.avatar).toEqual({ kind: "gem" });

    const roster = resolveMascotSelection({ snapshot, appearance: savedLook(null), lookKey: "lapis", rosterAvatar: { kind: "initials" } });
    expect(roster.source).toBe("roster");
    expect(roster.avatar).toEqual({ kind: "initials" });

    const unavailablePreview = resolveMascotSelection({
      snapshot,
      appearance: savedLook({ kind: "mascot", id: CHARACTER_ID }),
      lookKey: "lapis",
      previewAvatar: { kind: "mascot", id: "local.not-installed" },
      rosterAvatar: { kind: "initials" },
    });
    expect(unavailablePreview.source).toBe("saved");
    expect(unavailablePreview.unavailableBases).toEqual([{ source: "preview", id: "local.not-installed" }]);
  });
});
