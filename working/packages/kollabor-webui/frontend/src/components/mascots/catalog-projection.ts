import type { EngineApi } from "@/api";
import {
  getMascotAsset,
  MascotCatalogChangedError,
  type MascotCatalogSnapshot,
  type ResolvedMascotSelection,
} from "@/components/agents/mascot-catalog";
import { isCompatiblePart } from "./compatibility";
import type {
  MascotAssetLoader,
  MascotAssetRole,
  MascotCharacterItem,
  MascotPartItem,
  MascotRenderInput,
} from "./types";

export type MascotHostProjection = {
  input: MascotRenderInput;
  loadAsset: MascotAssetLoader;
};

type HostOptions = Pick<MascotRenderInput, "activity" | "viewport" | "presentation">;
type UnknownRecord = Record<string, unknown>;

function record(value: unknown): value is UnknownRecord {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function itemBase(value: unknown, kind: "character" | "part"): value is UnknownRecord & {
  schemaVersion: 1;
  kind: "character" | "part";
  id: string;
  label: string;
  source: "local" | "bundled";
  revision: string;
} {
  return record(value)
    && value.schemaVersion === 1
    && value.kind === kind
    && typeof value.id === "string"
    && typeof value.label === "string"
    && (value.source === "local" || value.source === "bundled")
    && typeof value.revision === "string"
    && /^[a-f0-9]{64}$/.test(value.revision);
}

function tuple3(value: unknown): value is [number, number, number] {
  return Array.isArray(value) && value.length === 3 && value.every((part) => typeof part === "number" && Number.isFinite(part));
}

function isCharacterItem(value: unknown): value is MascotCharacterItem {
  if (!itemBase(value, "character") || typeof value.poster !== "string" || !record(value.visual)) return false;
  const visual = value.visual;
  if (visual.format === "gltf") {
    if (typeof visual.model !== "string" || !record(visual.frame) || !tuple3(visual.frame.center) || !tuple3(visual.frame.size)) return false;
    if (!record(visual.activities) || !record(visual.activities.idle)) return false;
    if (typeof visual.activities.idle.clip !== "string" || typeof visual.activities.idle.loop !== "boolean") return false;
  } else if (visual.format === "frames2d") {
    if (!record(visual.defaultAnchors) || !record(visual.activities) || !record(visual.activities.idle)) return false;
    if (typeof visual.activities.idle.loop !== "boolean" || !Array.isArray(visual.activities.idle.frames)) return false;
  } else return false;
  return value.slots === undefined || record(value.slots);
}

function isPartItem(value: unknown): value is MascotPartItem {
  if (!itemBase(value, "part") || typeof value.slot !== "string" || typeof value.profile !== "string" || !record(value.visual)) return false;
  const visual = value.visual;
  if (visual.format === "overlay2d") return record(visual.poses) && Array.isArray(visual.poses.default);
  if (visual.format === "coat") return typeof visual.preset === "string";
  if (visual.format === "mesh3d" || visual.format === "skinnedMesh3d") return typeof visual.model === "string";
  return false;
}

/** Turn a pure catalog resolution into the exact renderer-neutral host contract. */
export function projectMascotHostSelection(
  api: EngineApi,
  snapshot: MascotCatalogSnapshot,
  selection: ResolvedMascotSelection,
  options: HostOptions,
): MascotHostProjection | null {
  const avatar = selection.avatar;
  if (selection.catalogRevision !== snapshot.revision || avatar.kind !== "mascot") return null;

  const characterEntry = snapshot.items.find((entry) => entry.id === avatar.id && entry.manifest.kind === "character");
  if (!characterEntry || !isCharacterItem(characterEntry.manifest)) return null;
  const character = characterEntry.manifest;
  if (selection.hostData?.character.id !== character.id) return null;

  const parts: Record<string, MascotPartItem> = {};
  for (const [slot, state] of Object.entries(selection.parts)) {
    if (state.status !== "selected") continue;
    const entry = snapshot.items.find((candidate) => candidate.id === state.id && candidate.manifest.kind === "part");
    if (!entry || !isPartItem(entry.manifest) || !isCompatiblePart(character, slot, entry.manifest)) return null;
    parts[slot] = entry.manifest;
  }

  const allowed = new Map<string, MascotCharacterItem | MascotPartItem>([[character.id, character]]);
  for (const part of Object.values(parts)) allowed.set(part.id, part);
  const loadAsset: MascotAssetLoader = async (manifest, role: MascotAssetRole) => {
    const current = allowed.get(manifest.id);
    if (!current || current.revision !== manifest.revision || current.kind !== manifest.kind) {
      throw new MascotCatalogChangedError();
    }
    const entry = snapshot.items.find((candidate) => candidate.id === current.id && candidate.revision === current.revision);
    if (!entry) throw new MascotCatalogChangedError();
    const blob = await getMascotAsset(api, snapshot, entry.manifest, role);
    return role === "model" ? blob.arrayBuffer() : blob;
  };

  return {
    input: {
      appearance: { character, parts },
      ...options,
    },
    loadAsset,
  };
}
