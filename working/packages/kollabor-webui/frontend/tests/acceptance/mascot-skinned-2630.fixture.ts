import { BufferGeometry, Material, Skeleton } from "three";
import {
  mountMascotHost,
  type MascotAssetLoader,
  type MascotCharacterItem,
  type MascotPartItem,
  type MascotRenderInput,
} from "../../src/components/mascots/index.ts";

const disposalCounts = { skeleton: 0, geometry: 0, material: 0 };
for (const [prototype, method, key] of [
  [Skeleton.prototype, "dispose", "skeleton"],
  [BufferGeometry.prototype, "dispose", "geometry"],
  [Material.prototype, "dispose", "material"],
] as const) {
  const original = prototype[method] as (...args: never[]) => void;
  (prototype as unknown as Record<string, (...args: never[]) => void>)[method] = function (...args: never[]) {
    disposalCounts[key] += 1;
    return original.apply(this, args);
  };
}

type AccessorSpec = { data: Float32Array | Uint16Array | Uint8Array; type: "SCALAR" | "VEC3" | "VEC4" | "MAT4"; componentType: 5121 | 5123 | 5126; min?: number[]; max?: number[] };
const encoder = new TextEncoder();

function glb(options: { skinOrder?: number[]; color: number[]; translation?: number; mismatchedInverseBind?: boolean; body?: boolean }): ArrayBuffer {
  const binary: number[] = [];
  const views: { buffer: number; byteOffset: number; byteLength: number; target?: number }[] = [];
  const accessors: Record<string, unknown>[] = [];
  const add = (spec: AccessorSpec, target?: number) => {
    while (binary.length % 4) binary.push(0);
    const byteOffset = binary.length;
    const bytes = new Uint8Array(spec.data.buffer, spec.data.byteOffset, spec.data.byteLength);
    binary.push(...bytes);
    const view = views.push({ buffer: 0, byteOffset, byteLength: bytes.length, ...(target ? { target } : {}) }) - 1;
    const accessor: Record<string, unknown> = { bufferView: view, componentType: spec.componentType, count: spec.data.length / ({ SCALAR: 1, VEC3: 3, VEC4: 4, MAT4: 16 }[spec.type]!), type: spec.type };
    if (spec.min) accessor.min = spec.min;
    if (spec.max) accessor.max = spec.max;
    accessors.push(accessor);
    return accessors.length - 1;
  };
  const body = options.body ?? false;
  const y0 = body ? -0.75 : -0.38;
  const y1 = body ? 0.75 : 0.24;
  const halfWidth = body ? 0.32 : 0.42;
  const position = add({ data: new Float32Array([-halfWidth, y0, 0, halfWidth, y0, 0, halfWidth, y1, 0, -halfWidth, y1, 0]), type: "VEC3", componentType: 5126, min: [-halfWidth, y0, 0], max: [halfWidth, y1, 0] }, 34962);
  const jointIndex = options.skinOrder?.indexOf(1) ?? 1;
  const joints = add({ data: new Uint8Array(Array.from({ length: 4 }, () => [jointIndex, 0, 0, 0]).flat()), type: "VEC4", componentType: 5121 }, 34962);
  const weights = add({ data: new Float32Array(Array.from({ length: 4 }, () => [1, 0, 0, 0]).flat()), type: "VEC4", componentType: 5126 }, 34962);
  const indices = add({ data: new Uint16Array([0, 1, 2, 0, 2, 3]), type: "SCALAR", componentType: 5123 }, 34963);
  const inverse = new Float32Array(32);
  for (let i = 0; i < 2; i += 1) inverse[i * 16] = inverse[i * 16 + 5] = inverse[i * 16 + 10] = inverse[i * 16 + 15] = 1;
  if (options.mismatchedInverseBind) inverse[16 + 12] = 0.25;
  const inverseBind = add({ data: inverse, type: "MAT4", componentType: 5126 });
  const input = body ? add({ data: new Float32Array([0, 1]), type: "SCALAR", componentType: 5126, min: [0], max: [1] }) : -1;
  const outputUp = body ? add({ data: new Float32Array([0, 0, 0, 0, options.translation ?? 0.42, 0]), type: "VEC3", componentType: 5126 }) : -1;
  const outputDown = body ? add({ data: new Float32Array([0, 0, 0, 0, -0.42, 0]), type: "VEC3", componentType: 5126 }) : -1;
  const skinOrder = options.skinOrder ?? [0, 1];
  const nodes: Record<string, unknown>[] = [
    { name: "Root", children: [1, 2] },
    { name: "Joint", translation: [0, 0, 0] },
    { name: body ? "WalkerBody" : "ClothingMesh", mesh: 0, skin: 0 },
  ];
  const document: Record<string, unknown> = {
    asset: { version: "2.0", generator: "issue-2630-skinned-browser-fixture" },
    extensionsUsed: ["KHR_materials_unlit"],
    extensionsRequired: ["KHR_materials_unlit"],
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes,
    skins: [{ name: "WalkerSkin", inverseBindMatrices: inverseBind, skeleton: 0, joints: skinOrder }],
    meshes: [{ primitives: [{ attributes: { POSITION: position, JOINTS_0: joints, WEIGHTS_0: weights }, indices, material: 0, mode: 4 }] }],
    materials: [{ extensions: { KHR_materials_unlit: {} }, pbrMetallicRoughness: { baseColorFactor: options.color, metallicFactor: 0, roughnessFactor: 1 } }],
    accessors,
    bufferViews: views,
    buffers: [{ byteLength: binary.length }],
  };
  if (body) document.animations = [
    { name: "Raise", samplers: [{ input, output: outputUp, interpolation: "LINEAR" }], channels: [{ sampler: 0, target: { node: 1, path: "translation" } }] },
    { name: "Lower", samplers: [{ input, output: outputDown, interpolation: "LINEAR" }], channels: [{ sampler: 0, target: { node: 1, path: "translation" } }] },
  ];
  const json = encoder.encode(JSON.stringify(document));
  const jsonLength = (json.length + 3) & ~3;
  while (binary.length % 4) binary.push(0);
  const bin = new Uint8Array(binary);
  const total = 12 + 8 + jsonLength + 8 + bin.length;
  const result = new ArrayBuffer(total);
  const view = new DataView(result);
  view.setUint32(0, 0x46546c67, true); view.setUint32(4, 2, true); view.setUint32(8, total, true);
  view.setUint32(12, jsonLength, true); view.setUint32(16, 0x4e4f534a, true);
  new Uint8Array(result, 20, json.length).set(json);
  new Uint8Array(result, 20 + json.length, jsonLength - json.length).fill(0x20);
  view.setUint32(20 + jsonLength, bin.length, true); view.setUint32(24 + jsonLength, 0x004e4942, true);
  new Uint8Array(result, 28 + jsonLength).set(bin);
  return result;
}

function png(): ArrayBuffer {
  const canvas = document.createElement("canvas"); canvas.width = canvas.height = 2;
  const context = canvas.getContext("2d")!; context.fillStyle = "#64748b"; context.fillRect(0, 0, 2, 2);
  const data = atob(canvas.toDataURL("image/png").split(",")[1]!);
  return Uint8Array.from(data, (char) => char.charCodeAt(0)).buffer;
}

const models = {
  character: glb({ color: [0.08, 0.25, 0.92, 1], body: true }),
  matchingClothing: glb({ skinOrder: [1, 0], color: [0.95, 0.08, 0.035, 1] }),
  mismatchedClothing: glb({ skinOrder: [1, 0], color: [0.95, 0.08, 0.035, 1], mismatchedInverseBind: true }),
};
const poster = png();
const characterManifest = {
  schemaVersion: 1, kind: "character", id: "local.synthetic-walker", label: "Synthetic Walker", poster: "poster.png",
  visual: { format: "gltf", model: "body.glb", frame: { center: [0, 0, 0], size: [1.2, 2, 0.2] }, activities: { idle: { clip: "Raise", loop: true }, working: { clip: "Lower", loop: true } } },
  slots: { clothing: { profile: "walker.body.v1", format: "skinnedMesh3d", skin: "WalkerSkin" } },
};
const matchingManifest = { schemaVersion: 1, kind: "part", id: "local.synthetic-clothing", label: "Synthetic Clothing", slot: "clothing", profile: "walker.body.v1", visual: { format: "skinnedMesh3d", model: "clothing.glb" } };
const mismatchManifest = { ...matchingManifest, id: "local.synthetic-mismatched-clothing", label: "Mismatched Clothing" };
const character = { ...characterManifest, source: "local", revision: "synthetic-v1" } as MascotCharacterItem;
const matching = { ...matchingManifest, source: "local", revision: "synthetic-v1" } as MascotPartItem;
const mismatch = { ...mismatchManifest, source: "local", revision: "synthetic-v1" } as MascotPartItem;
const map = new Map<string, ArrayBuffer>([[character.id, models.character], [matching.id, models.matchingClothing], [mismatch.id, models.mismatchedClothing]]);
let assetLoads = 0;
const loader: MascotAssetLoader = async (manifest, role) => {
  assetLoads += 1;
  (window as unknown as { __skinnedAssetLoads?: number }).__skinnedAssetLoads = assetLoads;
  return role === "poster" ? poster.slice(0) : map.get(manifest.id)!.slice(0);
};
const input = (part: MascotPartItem, activity: MascotRenderInput["activity"]): MascotRenderInput => ({
  appearance: { character, parts: { clothing: part } }, activity,
  viewport: { width: 240, height: 240, devicePixelRatio: Math.min(window.devicePixelRatio || 1, 2) },
  presentation: { live: true, reducedMotion: false },
});
const firstCanvas = document.querySelector<HTMLCanvasElement>("#first")!;
const secondCanvas = document.querySelector<HTMLCanvasElement>("#second")!;
const mismatchCanvas = document.querySelector<HTMLCanvasElement>("#mismatch")!;
const first = mountMascotHost(firstCanvas, input(matching, "idle"), loader);
const second = mountMascotHost(secondCanvas, input(matching, "working"), loader);
const rejected = mountMascotHost(mismatchCanvas, input(mismatch, "idle"), loader);
const status = document.querySelector<HTMLOutputElement>("[data-status]")!;

function redStats(canvas: HTMLCanvasElement) {
  const ctx = canvas.getContext("2d")!; const image = ctx.getImageData(0, 0, canvas.width, canvas.height);
  let count = 0, y = 0;
  for (let i = 0; i < image.data.length; i += 4) if (image.data[i]! > 170 && image.data[i + 1]! < 95 && image.data[i + 2]! < 75 && image.data[i + 3]! > 180) { count += 1; y += (i / 4 / canvas.width) | 0; }
  return { count, centroidY: count ? y / count : null };
}

window.addEventListener("pagehide", () => { first.dispose(); second.dispose(); rejected.dispose(); });
(window as unknown as { __skinnedFixture?: unknown }).__skinnedFixture = {
  models: Object.fromEntries(Object.entries(models).map(([name, bytes]) => [name, Array.from(new Uint8Array(bytes))])),
  poster: Array.from(new Uint8Array(poster)),
  manifests: { character: characterManifest, matching: matchingManifest, mismatch: mismatchManifest },
  byteSizes: Object.fromEntries(Object.entries(models).map(([name, bytes]) => [name, bytes.byteLength])),
};
(window as unknown as { __skinnedFixtureDispose?: () => unknown }).__skinnedFixtureDispose = () => {
  first.dispose(); second.dispose(); rejected.dispose();
  return { ...disposalCounts };
};
(window as unknown as { __skinnedFixtureRun?: () => Promise<unknown> }).__skinnedFixtureRun = async () => {
  const waitFrames = async (frames: number) => { for (let i = 0; i < frames; i += 1) await new Promise<void>((resolve) => requestAnimationFrame(() => resolve())); };
  await waitFrames(50);
  const idleInitial = redStats(firstCanvas); const workingInitial = redStats(secondCanvas); const mismatchInitial = redStats(mismatchCanvas);
  first.update(input(matching, "working"));
  second.update(input(matching, "idle"));
  // The 150 ms cross-fade runs on the clock, not on frames: under load 45 frames can end mid-blend, so wait
  // until both canvases have left their first pose, for up to 10 s.
  await waitFrames(45);
  let idleAfter = redStats(secondCanvas); let workingAfter = redStats(firstCanvas);
  const deadline = performance.now() + 10_000;
  while (performance.now() < deadline
    && (Math.abs(idleInitial.centroidY! - workingAfter.centroidY!) < 20 || Math.abs(workingInitial.centroidY! - idleAfter.centroidY!) < 20)) {
    await waitFrames(5);
    idleAfter = redStats(secondCanvas); workingAfter = redStats(firstCanvas);
  }
  const statusValue = { idleInitial, workingInitial, mismatchInitial, idleAfter, workingAfter };
  if (idleInitial.count === 0 || workingInitial.count === 0 || mismatchInitial.count !== 0
    || Math.abs(idleInitial.centroidY! - workingAfter.centroidY!) < 20
    || Math.abs(workingInitial.centroidY! - idleAfter.centroidY!) < 20) {
    throw new Error(`Skinned clothing browser acceptance failed: ${JSON.stringify(statusValue)}`);
  }
  status.textContent = JSON.stringify(statusValue);
  return statusValue;
};
