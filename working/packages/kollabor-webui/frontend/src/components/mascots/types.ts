/** Data-only contract shared by the mascot host and bundled authoring fixtures. */
export type MascotActivity =
  | "idle"
  | "thinking"
  | "speaking"
  | "typing"
  | "reading"
  | "searching"
  | "messaging"
  | "tasking"
  | "error"
  | "waiting"
  | "dreaming"
  | "dance"
  | "booting"
  | "offline";

export const MASCOT_ACTIVITIES: readonly MascotActivity[] = [
  "idle", "thinking", "speaking", "typing", "reading", "searching", "messaging",
  "tasking", "error", "waiting", "dreaming", "dance", "booting", "offline",
];
export type MascotMappedActivity = MascotActivity | "working";

export type Vec2 = readonly [number, number];
export type Vec3 = readonly [number, number, number];
export type FrameEnvelope = { center: Vec3; size: Vec3 };
export type AnimationClipSpec = { clip: string; loop: boolean };
export type MascotActivities<T> = { idle: T } & Partial<Record<Exclude<MascotMappedActivity, "idle">, T>>;

export type OverlayShape =
  | { shape: "ellipse"; cx: number; cy: number; rx: number; ry: number; fill: string }
  | { shape: "roundedRect"; x: number; y: number; width: number; height: number; radius: number; fill: string }
  | { shape: "polygon"; points: readonly Vec2[]; fill: string };

export type Overlay2DVisual = {
  format: "overlay2d";
  fit?: { band: number; fit: number; rise: number; coat?: "perch" | "press" };
  poses: { default: readonly OverlayShape[] } & Partial<Record<MascotMappedActivity, readonly OverlayShape[]>>;
};

export type CoatKnob =
  | "dark" | "tip" | "length" | "lie" | "sway" | "clump" | "fall"
  | "bangs" | "gloss" | "hairline" | "back" | "strip";
export type CoatKnobs = Partial<Record<CoatKnob, number>>;
export type CoatColor = "gem" | Vec3;
export type CoatVisual = {
  format: "coat";
  preset: string;
  color?: CoatColor;
  knobs?: Readonly<CoatKnobs>;
};

export type Mesh3DVisual = { format: "mesh3d"; model: string };
export type SkinnedMesh3DVisual = { format: "skinnedMesh3d"; model: string };

export type MascotFrame = {
  durationMs: number;
  shapes: readonly OverlayShape[];
  anchors?: Readonly<Record<string, readonly [number, number, number, number]>>;
};
export type Frames2DActivity = { loop: boolean; frames: readonly MascotFrame[] };

export type GLTFCharacterVisual = {
  format: "gltf";
  model: string;
  frame: FrameEnvelope;
  activities: MascotActivities<AnimationClipSpec>;
};

export type Frames2DCharacterVisual = {
  format: "frames2d";
  defaultAnchors: Readonly<Record<string, readonly [number, number, number, number]>>;
  activities: MascotActivities<Frames2DActivity>;
};

export type MascotCharacterVisual = GLTFCharacterVisual | Frames2DCharacterVisual;
export type MascotPartVisual = Overlay2DVisual | CoatVisual | Mesh3DVisual | SkinnedMesh3DVisual;

export type MascotSlot =
  | { profile: string; format: "overlay2d"; anchor: string; layer: "behind" | "front" }
  | { profile: string; format: "coat" }
  | { profile: string; format: "mesh3d"; anchor: string }
  | { profile: string; format: "skinnedMesh3d"; skin: string };

export type MascotCharacterManifest = {
  schemaVersion: 1;
  kind: "character";
  id: string;
  label: string;
  poster: string;
  visual: MascotCharacterVisual;
  slots?: Readonly<Record<string, MascotSlot>>;
};

export type MascotPartManifest = {
  schemaVersion: 1;
  kind: "part";
  id: string;
  label: string;
  slot: string;
  profile: string;
  visual: MascotPartVisual;
};

export type MascotManifest = MascotCharacterManifest | MascotPartManifest;
export type MascotCatalogItem<T extends MascotManifest> = T & {
  source: "local" | "bundled";
  revision: string;
  assets?: Partial<Record<MascotAssetRole, string>>;
};
export type MascotCharacterItem = MascotCatalogItem<MascotCharacterManifest>;
export type MascotPartItem = MascotCatalogItem<MascotPartManifest>;
export type MascotAppearance = {
  character: MascotCharacterItem;
  parts?: Readonly<Record<string, MascotPartItem>>;
};

export type MascotViewport = { width: number; height: number; devicePixelRatio?: number };
export type MascotPresentation = { live: boolean; reducedMotion: boolean; priority?: number };
export type MascotRenderInput = {
  appearance: MascotAppearance;
  activity: MascotActivity;
  viewport: MascotViewport;
  presentation: MascotPresentation;
};

export type MascotAssetRole = "model" | "poster";
export type MascotAssetLoader = (
  manifest: MascotCharacterItem | MascotPartItem,
  role: MascotAssetRole,
) => Promise<ArrayBuffer | Blob>;
export type MascotHostHandle = {
  update(input: MascotRenderInput): void;
  dispose(): void;
};
