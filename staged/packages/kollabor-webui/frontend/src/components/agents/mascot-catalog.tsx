import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, type AvatarSpec, type EngineApi, type GemAppearance, type GemLook } from "@/api";

type JsonObject = Record<string, unknown>;
type CatalogEntry = { id: string; revision: string; manifest: JsonObject };
export type MascotCatalogSnapshot = {
  revision: string;
  items: readonly CatalogEntry[];
  errors: readonly { file: string; code: string; field: string }[];
};

export type MascotAvatarSelection = AvatarSpec | { kind: "mascot"; id: string };
export type MascotPartSelection =
  | { status: "default" }
  | { status: "none" }
  | { status: "selected"; id: string; manifest: JsonObject }
  | { status: "missing"; id: string }
  | { status: "incompatible"; id: string }
  | { status: "invalid" };

export type ResolvedMascotSelection = {
  avatar: MascotAvatarSelection;
  source: "preview" | "saved" | "roster" | "gem";
  lookKey: string;
  catalogRevision: string;
  /** Full validated character manifest and valid selected parts for the future Avatar host. */
  hostData: { character: JsonObject; parts: Readonly<Record<string, JsonObject>> } | null;
  /** Catalog choices filtered by this base's exact slot/profile/format contract. */
  compatibleParts: Readonly<Record<string, readonly JsonObject[]>>;
  /** Per-slot states preserve a missing ID separately from explicit null (None). */
  parts: Readonly<Record<string, MascotPartSelection>>;
  unavailableBases: readonly { source: "preview" | "saved" | "roster"; id: string }[];
};

export class MascotCatalogChangedError extends Error {
  constructor() {
    super("Mascot catalog changed while loading an asset");
    this.name = "MascotCatalogChangedError";
  }
}

export class InvalidMascotCatalogError extends Error {
  constructor() {
    super("Engine returned an invalid mascot catalog");
    this.name = "InvalidMascotCatalogError";
  }
}

type ApiCache = {
  snapshot: MascotCatalogSnapshot | null;
  catalogRequest: Promise<MascotCatalogSnapshot> | null;
  /** A refresh waiting for the request in flight; refreshes made before its read starts share it. */
  queuedRefresh: Promise<MascotCatalogSnapshot> | null;
  assets: Map<string, Promise<Blob>>;
};

const apiCaches = new WeakMap<EngineApi, ApiCache>();
const REVISION = /^[0-9a-f]{64}$/;
const GEM_PROFILES: Readonly<Record<string, { slots: ReadonlySet<string>; format: string }>> = {
  "gem.crown.v1": { slots: new Set(["headwear"]), format: "overlay2d" },
  "gem.face.v1": { slots: new Set(["face", "eyes", "eyewear"]), format: "overlay2d" },
  "gem.coat.v1": { slots: new Set(["hair", "fur"]), format: "coat" },
};
const GEM_SLOTS = ["headwear", "face", "eyes", "eyewear", "hair", "fur"] as const;

function record(value: unknown): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function getApiCache(api: EngineApi): ApiCache {
  let cache = apiCaches.get(api);
  if (!cache) {
    cache = { snapshot: null, catalogRequest: null, queuedRefresh: null, assets: new Map() };
    apiCaches.set(api, cache);
  }
  return cache;
}

function parseCatalog(value: unknown): MascotCatalogSnapshot {
  if (!record(value) || typeof value.catalogRevision !== "string" || !REVISION.test(value.catalogRevision)) {
    throw new InvalidMascotCatalogError();
  }
  if (!Array.isArray(value.items) || !Array.isArray(value.errors)) throw new InvalidMascotCatalogError();

  const seen = new Set<string>();
  const items: CatalogEntry[] = [];
  for (const candidate of value.items) {
    if (
      !record(candidate) ||
      candidate.schemaVersion !== 1 ||
      (candidate.kind !== "character" && candidate.kind !== "part") ||
      typeof candidate.id !== "string" ||
      typeof candidate.label !== "string" ||
      (candidate.source !== "local" && candidate.source !== "bundled") ||
      typeof candidate.revision !== "string" ||
      !REVISION.test(candidate.revision) ||
      !record(candidate.visual) ||
      seen.has(candidate.id)
    ) {
      throw new InvalidMascotCatalogError();
    }
    seen.add(candidate.id);
    items.push({ id: candidate.id, revision: candidate.revision, manifest: candidate });
  }

  const errors = value.errors.flatMap((candidate) => {
    if (!record(candidate)) return [];
    const { file, code, field } = candidate;
    return typeof file === "string" && typeof code === "string" && typeof field === "string"
      ? [{ file: file.slice(0, 128), code: code.slice(0, 128), field: field.slice(0, 128) }]
      : [];
  });
  return { revision: value.catalogRevision, items, errors: errors.slice(0, 256) };
}

const LABELS_KEY = "kollab.mascot-labels.v1";

function readLabels(): Record<string, string> {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(LABELS_KEY) ?? "{}");
    if (!record(value)) return {};
    return Object.fromEntries(Object.entries(value).filter((entry): entry is [string, string] => typeof entry[1] === "string"));
  } catch {
    return {};
  }
}

/** Keeps each item's label in this browser, so a notice about one that is gone later names it as the person saw it. */
function rememberLabels(snapshot: MascotCatalogSnapshot): void {
  const labels = readLabels();
  let changed = false;
  for (const item of snapshot.items) {
    const label = item.manifest.label;
    if (typeof label === "string" && labels[item.id] !== label) {
      labels[item.id] = label;
      changed = true;
    }
  }
  if (!changed) return;
  try {
    localStorage.setItem(LABELS_KEY, JSON.stringify(labels));
  } catch {
    // Storage is off or full: notices fall back to a name made from the id.
  }
}

/** A gone item's name: the label this browser last saw, else one made from its id ("local.clay-walker" reads as Clay Walker). */
export function mascotName(id: string): string {
  const label = readLabels()[id];
  if (label) return label;
  const name = id.slice(id.indexOf(".") + 1).split(/[-_]+/).filter(Boolean);
  return name.length ? name.map((word) => word[0].toUpperCase() + word.slice(1)).join(" ") : id;
}

/**
 * One cached request per EngineApi instance. A plain read joins the request in flight. A refresh asks again after
 * it, because that read may have started before the change the refresh follows (an Apps add, a CLI install);
 * refreshes made before that new read starts share it.
 */
export function getMascotCatalog(api: EngineApi, refresh = false): Promise<MascotCatalogSnapshot> {
  const cache = getApiCache(api);
  const pending = cache.catalogRequest;
  if (pending && !refresh) return pending;
  if (!pending && !refresh && cache.snapshot) return Promise.resolve(cache.snapshot);
  if (pending && cache.queuedRefresh) return cache.queuedRefresh;

  let request!: Promise<MascotCatalogSnapshot>;
  const read = pending
    ? pending.then(() => undefined, () => undefined).then(() => {
        if (cache.queuedRefresh === request) cache.queuedRefresh = null;
        return api.getMascotCatalog<unknown>();
      })
    : api.getMascotCatalog<unknown>();
  request = read.then(parseCatalog).then(
    (snapshot) => {
      if (cache.catalogRequest === request) cache.catalogRequest = null;
      rememberLabels(snapshot);
      // Reads run one after another (a refresh waits for the read in flight), so this one is the newest. The
      // same revision is the same catalog: keep the object, so loads holding it stay current.
      if (cache.snapshot?.revision === snapshot.revision) return cache.snapshot;
      cache.assets.clear();
      cache.snapshot = snapshot;
      return snapshot;
    },
    (error: unknown) => {
      if (cache.queuedRefresh === request) cache.queuedRefresh = null;
      if (cache.catalogRequest === request) cache.catalogRequest = null;
      throw error;
    },
  );
  cache.catalogRequest = request;
  if (pending) cache.queuedRefresh = request;
  return request;
}

/** Load only an asset from the currently cached catalog revision through EngineApi's authenticated request path. */
export function getMascotAsset(
  api: EngineApi,
  snapshot: MascotCatalogSnapshot,
  entry: JsonObject,
  role: "model" | "poster",
): Promise<Blob> {
  const cache = getApiCache(api);
  const id = entry.id;
  const revision = entry.revision;
  const assets = entry.assets;
  if (
    typeof id !== "string" ||
    typeof revision !== "string" ||
    !REVISION.test(revision) ||
    !record(assets) ||
    typeof assets[role] !== "string" ||
    cache.snapshot?.revision !== snapshot.revision ||
    !cache.snapshot.items.some((item) => item.id === id && item.revision === revision)
  ) {
    return Promise.reject(new MascotCatalogChangedError());
  }

  const key = `${snapshot.revision}\0${id}\0${revision}\0${role}`;
  const cached = cache.assets.get(key);
  if (cached) return cached;

  const request = api.getMascotAsset(id, revision, role).then((blob) => {
    if (cache.snapshot?.revision !== snapshot.revision) throw new MascotCatalogChangedError();
    return blob;
  });
  cache.assets.set(key, request);
  void request.catch(() => {
    if (cache.assets.get(key) === request) cache.assets.delete(key);
  });
  return request;
}

/**
 * Retry a stale authenticated asset response once against the current catalog.
 * Concurrent stale reads share the API instance's refresh request and asset cache.
 */
export async function getMascotAssetWithRefresh(
  api: EngineApi,
  snapshot: MascotCatalogSnapshot,
  entry: JsonObject,
  role: "model" | "poster",
  refresh: () => Promise<MascotCatalogSnapshot>,
): Promise<Blob> {
  try {
    return await getMascotAsset(api, snapshot, entry, role);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 404) throw error;

    const cache = getApiCache(api);
    const latest = cache.snapshot && cache.snapshot.revision !== snapshot.revision
      ? cache.snapshot
      : await refresh();
    if (getApiCache(api).snapshot !== latest) throw new MascotCatalogChangedError();

    const id = entry.id;
    const updated = typeof id === "string" ? latest.items.find((item) => item.id === id) : undefined;
    if (!updated || !record(updated.manifest.assets) || typeof updated.manifest.assets[role] !== "string") {
      throw error;
    }
    // This second read is deliberately terminal: a second 404 reaches the caller.
    return getMascotAsset(api, latest, updated.manifest, role);
  }
}

function itemById(snapshot: MascotCatalogSnapshot, id: string, kind: "character" | "part"): CatalogEntry | undefined {
  return snapshot.items.find((item) => item.id === id && item.manifest.kind === kind);
}

/** Match the contract exactly. No profile, slot, or format coercion is allowed. */
export function isMascotPartCompatible(base: JsonObject, part: JsonObject): boolean {
  if (base.id === "kollab.gem") {
    if (part.kind !== "part" || typeof part.slot !== "string" || typeof part.profile !== "string" || !record(part.visual)) {
      return false;
    }
    const profile = GEM_PROFILES[part.profile];
    return Boolean(profile && profile.slots.has(part.slot) && profile.format === part.visual.format);
  }

  if (base.kind === "character") {
    if (part.kind !== "part" || typeof part.slot !== "string" || typeof part.profile !== "string" || !record(part.visual)) {
      return false;
    }
    const slots = base.slots;
    if (!record(slots)) return false;
    const slot = slots[part.slot];
    return (
      record(slot) &&
      slot.profile === part.profile &&
      slot.format === part.visual.format
    );
  }

  return false;
}

function isAvatarChoice(value: unknown): value is MascotAvatarSelection {
  if (!record(value) || typeof value.kind !== "string") return false;
  if (value.kind === "mascot") return typeof value.id === "string" && value.id.length > 0;
  if (value.kind === "gem" || value.kind === "initials") return true;
  if (value.kind === "emoji") return typeof value.value === "string";
  return value.kind === "image" && typeof value.url === "string";
}

type Candidate = { avatar: MascotAvatarSelection; source: "preview" | "saved" | "roster" | "gem" };

function availableParts(snapshot: MascotCatalogSnapshot, base: JsonObject): Record<string, JsonObject[]> {
  const compatible: Record<string, JsonObject[]> = {};
  for (const item of snapshot.items) {
    const manifest = item.manifest;
    if (manifest.kind !== "part" || typeof manifest.slot !== "string" || !isMascotPartCompatible(base, manifest)) continue;
    (compatible[manifest.slot] ??= []).push(manifest);
  }
  return compatible;
}

/**
 * Resolve one agent's base and its saved parts. `lookKey` is supplied by the existing
 * gem-appearance identity helper so same-named agents in different scopes never share picks.
 */
export function resolveMascotSelection({
  snapshot,
  appearance,
  lookKey,
  rosterAvatar,
  previewAvatar,
}: {
  snapshot: MascotCatalogSnapshot;
  appearance: GemAppearance | null;
  lookKey: string;
  rosterAvatar?: MascotAvatarSelection | null;
  previewAvatar?: MascotAvatarSelection | null;
}): ResolvedMascotSelection {
  const savedLook = appearance?.gems?.[lookKey] as (GemLook & { avatar?: unknown }) | undefined;
  const choices: Candidate[] = [];
  if (previewAvatar && isAvatarChoice(previewAvatar)) choices.push({ avatar: previewAvatar, source: "preview" });
  if (isAvatarChoice(savedLook?.avatar)) choices.push({ avatar: savedLook.avatar, source: "saved" });
  if (rosterAvatar && isAvatarChoice(rosterAvatar)) choices.push({ avatar: rosterAvatar, source: "roster" });
  choices.push({ avatar: { kind: "gem" }, source: "gem" });

  const unavailableBases: { source: "preview" | "saved" | "roster"; id: string }[] = [];
  let selected: Candidate | undefined;
  let characterEntry: CatalogEntry | undefined;
  for (const candidate of choices) {
    if (candidate.avatar.kind !== "mascot") {
      selected = candidate;
      break;
    }
    const entry = itemById(snapshot, candidate.avatar.id, "character");
    if (entry) {
      selected = candidate;
      characterEntry = entry;
      break;
    }
    if (candidate.source !== "gem") unavailableBases.push({ source: candidate.source, id: candidate.avatar.id });
  }

  // The built-in gem itself has no manifest in the user catalog.
  selected ??= { avatar: { kind: "gem" }, source: "gem" };
  const avatar = selected.avatar;
  const baseManifest = avatar.kind === "mascot" ? characterEntry?.manifest : undefined;
  const compatible = baseManifest ? availableParts(snapshot, baseManifest) : avatar.kind === "gem" ? availableParts(snapshot, { kind: "character", id: "kollab.gem" }) : {};
  const savedPartsByCharacter = savedLook?.partsByCharacter as Record<string, Record<string, unknown>> | undefined;
  const savedParts = baseManifest || avatar.kind === "gem" ? savedPartsByCharacter?.[avatar.kind === "mascot" ? avatar.id : "kollab.gem"] : undefined;
  const parts: Record<string, MascotPartSelection> = {};
  const selectedParts: Record<string, JsonObject> = {};

  const baseSlots = baseManifest?.slots;
  if (record(baseSlots)) {
    for (const slot of Object.keys(baseSlots)) parts[slot] = { status: "default" };
  } else if (avatar.kind === "gem") {
    for (const slot of GEM_SLOTS) parts[slot] = { status: "default" };
  }

  for (const [slot, value] of Object.entries(savedParts ?? {})) {
    if (value === null) {
      parts[slot] = { status: "none" };
      continue;
    }
    if (typeof value !== "string") {
      parts[slot] = { status: "invalid" };
      continue;
    }
    const entry = itemById(snapshot, value, "part");
    if (!entry) {
      parts[slot] = { status: "missing", id: value };
      continue;
    }
    const manifest = entry.manifest;
    if (manifest.slot !== slot || !(baseManifest || avatar.kind === "gem" ? isMascotPartCompatible(baseManifest ?? { kind: "character", id: "kollab.gem" }, manifest) : false)) {
      parts[slot] = { status: "incompatible", id: value };
      continue;
    }
    parts[slot] = { status: "selected", id: value, manifest };
    selectedParts[slot] = manifest;
  }

  return {
    avatar,
    source: selected.source,
    lookKey,
    catalogRevision: snapshot.revision,
    hostData: baseManifest ? { character: baseManifest, parts: selectedParts } : null,
    compatibleParts: compatible,
    parts,
    unavailableBases,
  };
}

type MascotCatalogContextValue = {
  snapshot: MascotCatalogSnapshot | null;
  loading: boolean;
  error: unknown;
  /** Properties can call this on open to observe installs made during this session. */
  refresh: () => Promise<MascotCatalogSnapshot>;
  loadAsset: (entry: JsonObject, role: "model" | "poster", revision?: string) => Promise<Blob>;
};

const MascotCatalogContext = createContext<MascotCatalogContextValue | null>(null);

export function MascotCatalogProvider({ api, children }: { api: EngineApi; children: ReactNode }) {
  const [state, setState] = useState<{ api: EngineApi; snapshot: MascotCatalogSnapshot | null; loading: boolean; error: unknown }>({
    api,
    snapshot: null,
    loading: true,
    error: null,
  });

  useEffect(() => {
    let active = true;
    setState((current) => ({ api, snapshot: current.api === api ? current.snapshot : null, loading: true, error: null }));
    void getMascotCatalog(api).then(
      (snapshot) => {
        if (active) setState({ api, snapshot, loading: false, error: null });
      },
      (error: unknown) => {
        if (active) setState((current) => ({ api, snapshot: current.api === api ? current.snapshot : null, loading: false, error }));
      },
    );
    return () => {
      active = false;
    };
  }, [api]);

  const refresh = useCallback(async () => {
    setState((current) => ({ api, snapshot: current.api === api ? current.snapshot : null, loading: true, error: null }));
    try {
      const snapshot = await getMascotCatalog(api, true);
      setState({ api, snapshot, loading: false, error: null });
      return snapshot;
    } catch (error) {
      setState((current) => ({ api, snapshot: current.api === api ? current.snapshot : null, loading: false, error }));
      throw error;
    }
  }, [api]);

  const loadAsset = useCallback(
    (entry: JsonObject, role: "model" | "poster", revision = state.snapshot?.revision ?? "") => {
      if (!state.snapshot || revision !== state.snapshot.revision) return Promise.reject(new MascotCatalogChangedError());
      return getMascotAssetWithRefresh(api, state.snapshot, entry, role, refresh);
    },
    [api, state.snapshot, refresh],
  );
  const current = state.api === api ? state : { api, snapshot: null, loading: true, error: null };
  const value = useMemo<MascotCatalogContextValue>(
    () => ({ snapshot: current.snapshot, loading: current.loading, error: current.error, refresh, loadAsset }),
    [current.snapshot, current.loading, current.error, refresh, loadAsset],
  );
  return <MascotCatalogContext.Provider value={value}>{children}</MascotCatalogContext.Provider>;
}

/** The engine's installed mascots; null outside a MascotCatalogProvider (dev pages, tests). */
export function useMascotCatalog(): MascotCatalogContextValue | null {
  return useContext(MascotCatalogContext);
}
