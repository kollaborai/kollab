import {
  AnimationAction,
  AnimationMixer,
  AmbientLight,
  Box3,
  DirectionalLight,
  LoopOnce,
  LoopRepeat,
  PerspectiveCamera,
  Scene,
  SRGBColorSpace,
  Vector3,
  WebGLRenderer,
  type Object3D,
} from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import type { GLTF } from "three/addons/loaders/GLTFLoader.js";
import { resolveActivity } from "./activity";
import { isCompatiblePart } from "./compatibility";
import { bindSkinnedAttachment, disposeSkinnedSkeletons, nodeByFileName, plainUnboundSkins } from "./skinned-attachment";
import { LiveSlotBudget } from "./live-slot-budget";
import type {
  AnimationClipSpec,
  MascotActivity,
  MascotAssetLoader,
  MascotCharacterItem,
  MascotMappedActivity,
  MascotPartItem,
} from "./types";

type Instance = {
  canvas: HTMLCanvasElement;
  ctx: CanvasRenderingContext2D;
  scene: Scene;
  camera: PerspectiveCamera;
  gltf: GLTF;
  mixer: AnimationMixer;
  action: AnimationAction | null;
  activity: MascotActivity | null;
  enteredAt: number;
  lastAt: number;
  generation: number;
  loadedObjects: Object3D[];
};
type SharedRenderer = { renderer: WebGLRenderer; canvas: HTMLCanvasElement; users: number; reserved: number; instances: Set<Instance> };
let shared: SharedRenderer | null = null;
const liveSlots = new LiveSlotBudget(4);
const stillSlots = new LiveSlotBudget(1);

type GLBJson = {
  buffers?: Array<{ byteLength?: number; uri?: string }>;
  images?: Array<{ bufferView?: number; mimeType?: string; uri?: string }>;
  extensionsUsed?: string[];
  extensionsRequired?: string[];
  nodes?: Array<{ camera?: number }>;
  skins?: Array<{ joints?: number[] }>;
  animations?: Array<{ samplers?: Array<{ input?: number }> }>;
  scenes?: Array<{ nodes?: number[] }>;
  scene?: number;
};

/** Reject external resources and oversized scene structure before creating a WebGL context. */
export function inspectGLB(bytes: ArrayBuffer): GLBJson {
  if (bytes.byteLength < 20 || bytes.byteLength > 8 * 1024 * 1024) throw new Error("GLB size is outside the accepted range");
  const view = new DataView(bytes);
  if (view.getUint32(0, true) !== 0x46546c67 || view.getUint32(4, true) !== 2 || view.getUint32(8, true) !== bytes.byteLength) {
    throw new Error("Invalid GLB header");
  }
  let offset = 12;
  let document: GLBJson | null = null;
  let binaryLength = -1;
  while (offset < bytes.byteLength) {
    if (offset + 8 > bytes.byteLength) throw new Error("Truncated GLB chunk header");
    const length = view.getUint32(offset, true);
    const type = view.getUint32(offset + 4, true);
    offset += 8;
    if (length % 4 !== 0 || offset + length > bytes.byteLength) throw new Error("Invalid GLB chunk length");
    if (type === 0x4e4f534a && document === null) {
      document = JSON.parse(new TextDecoder().decode(new Uint8Array(bytes, offset, length)).trim()) as GLBJson;
    } else if (type === 0x004e4942 && binaryLength < 0) {
      binaryLength = length;
    } else {
      throw new Error("GLB must contain one JSON chunk and one BIN chunk");
    }
    offset += length;
  }
  if (!document || binaryLength < 0 || offset !== bytes.byteLength) throw new Error("GLB is missing its self-contained buffers");
  const buffers = document.buffers ?? [];
  const byteLength = buffers[0]?.byteLength ?? -1;
  if (buffers.length !== 1 || buffers[0]?.uri || !Number.isInteger(byteLength) || byteLength > binaryLength || binaryLength - byteLength > 3) {
    throw new Error("GLB must use one embedded binary buffer");
  }
  if (document.scenes?.length !== 1 || (document.scene ?? 0) !== 0 || (document.nodes ?? []).some((node) => node.camera !== undefined)) {
    throw new Error("GLB must have one camera-free scene");
  }
  if ((document.nodes?.length ?? 0) > 128 || (document.skins ?? []).some((skin) => (skin.joints?.length ?? 0) > 64)
    || (document.animations?.length ?? 0) > 16 || (document.images?.length ?? 0) > 4) {
    throw new Error("GLB scene exceeds renderer limits");
  }
  const supported = new Set(["KHR_materials_unlit"]);
  if ([...(document.extensionsUsed ?? []), ...(document.extensionsRequired ?? [])].some((extension) => !supported.has(extension))) {
    throw new Error("GLB declares an unsupported extension");
  }
  if ((document.images ?? []).some((image) => image.uri || !Number.isInteger(image.bufferView)
    || !["image/png", "image/jpeg"].includes(image.mimeType ?? ""))) {
    throw new Error("GLB images must be embedded PNG or JPEG data");
  }
  return document;
}

function acquireRenderer(): SharedRenderer | null {
  if (!shared) {
    try {
      const canvas = document.createElement("canvas");
      const renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "low-power" });
      renderer.setPixelRatio(1); // draws pass sizes already in device pixels
      renderer.setClearColor(0x000000, 0);
      renderer.outputColorSpace = SRGBColorSpace;
      const owner = { renderer, canvas, users: 0, reserved: 0, instances: new Set<Instance>() };
      canvas.addEventListener("webglcontextlost", (event) => {
        if (shared !== owner) return;
        event.preventDefault();
        canvas.dataset.contextLost = "true";
        window.dispatchEvent(new Event("mascot-webgl-context-lost"));
      });
      canvas.addEventListener("webglcontextrestored", () => {
        if (shared !== owner) return;
        delete canvas.dataset.contextLost;
        window.dispatchEvent(new Event("mascot-webgl-context-restored"));
        if (shared === owner && owner.users === 0) {
          shared = null;
          owner.renderer.dispose();
          owner.renderer.forceContextLoss();
        }
      });
      shared = owner;
    } catch {
      return null;
    }
  }
  shared.users += 1;
  return shared;
}

function releaseRenderer(owner: SharedRenderer): void {
  if (shared !== owner) return;
  owner.users -= 1;
  if (owner.users > 0 || owner.canvas.dataset.contextLost === "true") return;
  shared = null;
  owner.renderer.dispose();
  owner.renderer.forceContextLoss();
}

function disposeObject(root: Object3D): void {
  const images = new Set<ImageBitmap>();
  root.traverse((node) => {
    const mesh = node as Object3D & { geometry?: { dispose(): void }; material?: unknown };
    mesh.geometry?.dispose();
    const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    for (const item of materials) {
      const material = item as { dispose?: () => void; [key: string]: unknown } | undefined;
      if (!material) continue;
      for (const value of Object.values(material)) {
        const texture = value as { isTexture?: boolean; image?: unknown; dispose?: () => void } | undefined;
        if (texture?.isTexture) {
          if (typeof ImageBitmap !== "undefined" && texture.image instanceof ImageBitmap) images.add(texture.image);
          texture.dispose?.();
        }
      }
      material.dispose?.();
    }
  });
  images.forEach((image) => image.close());
  disposeSkinnedSkeletons(root);
}

function parseGLB(bytes: ArrayBuffer): Promise<GLTF> {
  return new Promise<GLTF>((resolve, reject) => new GLTFLoader().parse(bytes, "", resolve, reject)).then((gltf) => {
    plainUnboundSkins(gltf);
    return gltf;
  });
}

export type ThreeMascotInstance = {
  draw(now: number, delta: number): void;
  updateActivity(activity: MascotActivity, now: number): void;
  dispose(): void;
};

/** Integration seam: the owner supplies its renderer/compositor and retains backend lifecycle. */
export type Mascot3DBackend = {
  render(
    scene: Scene,
    camera: PerspectiveCamera,
    output: CanvasRenderingContext2D,
    canvas: HTMLCanvasElement,
    width: number,
    height: number,
  ): void;
};

/** Creates an isolated scene and AnimationMixer on the shared document renderer. */
export async function mountThreeMascot(
  canvas: HTMLCanvasElement,
  character: MascotCharacterItem,
  parts: Readonly<Record<string, MascotPartItem>> | undefined,
  activity: MascotActivity,
  loadAsset: MascotAssetLoader,
  now: number,
  backend?: Mascot3DBackend,
  options: { priority?: number; signal?: AbortSignal; still?: boolean } = {},
): Promise<ThreeMascotInstance | null> {
  if (character.visual.format !== "gltf") return null;
  const releaseSlot = await (options.still ? stillSlots : liveSlots).acquire(options.priority ?? 0, options.signal);
  if (!releaseSlot) return null;
  let cleanupResources: (() => void) | undefined;
  const abort = () => { releaseSlot(); cleanupResources?.(); };
  options.signal?.addEventListener("abort", abort, { once: true });
  const checkAbort = () => {
    if (options.signal?.aborted) throw new DOMException("Mascot mount was cancelled", "AbortError");
  };
  let gltf: GLTF | undefined;
  try {
    checkAbort();
    const bytes = await loadAsset(character, "model");
    checkAbort();
    if (!(bytes instanceof ArrayBuffer)) throw new TypeError("model loader must return bytes");
    inspectGLB(bytes);
    gltf = await parseGLB(bytes);
    checkAbort();
    if (gltf.animations.length > 16 || gltf.animations.some((clip) => clip.duration > 20)) throw new Error("GLB animation exceeds renderer limits");
  } catch {
    if (gltf) disposeObject(gltf.scene);
    options.signal?.removeEventListener("abort", abort);
    releaseSlot();
    return null;
  }
  const model = gltf;
  const owner = backend ? null : acquireRenderer();
  if (!backend && !owner) { disposeObject(gltf.scene); options.signal?.removeEventListener("abort", abort); releaseSlot(); return null; }
  if (owner && !options.still && owner.instances.size + owner.reserved >= 4) {
    disposeObject(gltf.scene);
    releaseRenderer(owner);
    options.signal?.removeEventListener("abort", abort);
    releaseSlot();
    return null;
  }
  if (owner && !options.still) owner.reserved += 1;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    if (owner && !options.still) owner.reserved -= 1;
    disposeObject(gltf.scene);
    if (owner) releaseRenderer(owner);
    options.signal?.removeEventListener("abort", abort);
    releaseSlot();
    return null;
  }
  const scene = new Scene();
  scene.add(gltf.scene);
  scene.add(new AmbientLight(0xffffff, 2));
  const keyLight = new DirectionalLight(0xffffff, 2.2);
  keyLight.position.set(-3, 5, 6);
  scene.add(keyLight);
  const fillLight = new DirectionalLight(0xc4d7ff, 0.8);
  fillLight.position.set(4, 1, 3);
  scene.add(fillLight);
  const frame = character.visual.frame;
  const fov = 32;
  const camera = new PerspectiveCamera(fov, 1, 0.01, 100);
  const center = new Vector3(...frame.center);
  camera.position.copy(center).add(new Vector3(0, 0, Math.max(frame.size[1] * 1.7, 1)));
  camera.lookAt(center);
  const mixer = new AnimationMixer(gltf.scene);
  const loadedObjects: Object3D[] = [gltf.scene];
  const instance: Instance = { canvas, ctx, scene, camera, gltf, mixer, action: null, activity: null, enteredAt: now, lastAt: now, generation: 0, loadedObjects };
  if (owner && !options.still) owner.reserved -= 1;
  if (!options.still) owner?.instances.add(instance);
  let disposed = false;
  cleanupResources = () => {
    if (disposed) return;
    disposed = true;
    instance.mixer.stopAllAction();
    owner?.instances.delete(instance);
    instance.loadedObjects.forEach(disposeObject);
    releaseSlot();
    if (owner) releaseRenderer(owner);
  };

  // Parts either inherit a named rigid anchor or share the selected character skin's live bones.
  await Promise.all(Object.entries(parts ?? {}).map(async ([slot, part]) => {
    if (!isCompatiblePart(character, slot, part)
      || (part.visual.format !== "mesh3d" && part.visual.format !== "skinnedMesh3d")) return;
    let attachment: GLTF | null = null;
    try {
      const bytes = await loadAsset(part, "model");
      checkAbort();
      if (!(bytes instanceof ArrayBuffer)) return;
      inspectGLB(bytes);
      attachment = await parseGLB(bytes);
      checkAbort();
      const selectedSlot = character.slots?.[part.slot];
      if (part.visual.format === "mesh3d" && selectedSlot?.format === "mesh3d") {
        // A rigid part never plays clips; any its file holds are ignored, as the catalog allows them.
        const anchor = nodeByFileName(model, selectedSlot.anchor);
        if (!anchor) throw new Error("Rigid wearable anchor is missing");
        anchor.add(attachment.scene);
      } else if (part.visual.format === "skinnedMesh3d" && selectedSlot?.format === "skinnedMesh3d") {
        bindSkinnedAttachment(model, attachment, selectedSlot.skin);
        model.scene.add(attachment.scene);
      } else {
        disposeObject(attachment.scene);
        attachment = null;
        return;
      }
      attachment = null;
    } catch {
      if (attachment) disposeObject(attachment.scene);
      // One unavailable wearable never prevents the resolved base character from drawing.
    }
  }));
  if (options.signal?.aborted) {
    cleanupResources();
    options.signal.removeEventListener("abort", abort);
    return null;
  }

  const setActivity = (next: MascotActivity, at: number) => {
    if (next === instance.activity) return;
    instance.activity = next;
    instance.enteredAt = at;
    const visual = character.visual;
    const activities = visual.activities as Partial<Record<MascotMappedActivity, AnimationClipSpec>>;
    const key = resolveActivity(activities, next);
    const spec = key ? activities[key] : undefined;
    if (!spec) return;
    const clip = model.animations.find((candidate) => candidate.name === spec.clip);
    if (!clip) return;
    const previous = instance.action;
    const action = mixer.clipAction(clip);
    if (action === previous) {
      // A one-shot entered from another one-shot of the same clip plays again; from a loop it finishes the cycle.
      const restart = !spec.loop && action.loop === LoopOnce;
      action.setLoop(spec.loop ? LoopRepeat : LoopOnce, spec.loop ? Infinity : 1);
      action.clampWhenFinished = !spec.loop;
      if (spec.loop) { action.paused = false; action.enabled = true; }
      if (restart) { action.reset(); action.play(); }
      return;
    }
    action.reset();
    action.setLoop(spec.loop ? LoopRepeat : LoopOnce, spec.loop ? Infinity : 1);
    action.clampWhenFinished = !spec.loop;
    action.enabled = true;
    action.play();
    if (previous) action.crossFadeFrom(previous, 0.15, false);
    instance.action = action;
  };
  setActivity(activity, now);

  return {
    draw(at, delta) {
      if (disposed || (owner && owner !== shared)) return;
      if (owner?.canvas.dataset.contextLost === "true") return;
      instance.lastAt = at;
      mixer.update(Math.min(delta, 0.1));
      const width = Math.max(1, Math.round(canvas.clientWidth || canvas.width || 128));
      const height = Math.max(1, Math.round(canvas.clientHeight || canvas.height || 128));
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const pixelWidth = Math.max(1, Math.round(width * ratio));
      const pixelHeight = Math.max(1, Math.round(height * ratio));
      const aspect = pixelWidth / pixelHeight;
      camera.aspect = aspect;
      const fit = Math.max(frame.size[1], frame.size[0] / aspect, frame.size[2]);
      const distance = fit * 0.5 / Math.tan((fov * Math.PI) / 360) / 0.8;
      const z = Math.max(distance, 1);
      camera.position.copy(center).add(new Vector3(0, 0, z));
      camera.lookAt(center);
      // The clip range follows the frame, so any frame size the catalog accepts stays in view.
      camera.near = z / 100;
      camera.far = z + Math.max(...frame.size) * 2;
      camera.updateProjectionMatrix();
      if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
        canvas.width = pixelWidth;
        canvas.height = pixelHeight;
      }
      // The poster and 2D paths draw in CSS pixels through a scale transform; this path draws in device pixels.
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, pixelWidth, pixelHeight);
      if (backend) {
        backend.render(scene, camera, ctx, canvas, pixelWidth, pixelHeight);
      } else if (owner) {
        owner.renderer.setSize(pixelWidth, pixelHeight, false);
        owner.renderer.setViewport(0, 0, pixelWidth, pixelHeight);
        owner.renderer.setScissorTest(false);
        owner.renderer.clear(true, true, true);
        owner.renderer.render(scene, camera);
        ctx.drawImage(owner.canvas, 0, 0, pixelWidth, pixelHeight);
      }
    },
    updateActivity: setActivity,
    dispose() {
      options.signal?.removeEventListener("abort", abort);
      cleanupResources?.();
    },
  };
}

/** Inspect the declared envelope against every sampled clip pose in an authoring fixture. */
export function frameContainsAnimatedModel(gltf: GLTF, frame: { center: readonly [number, number, number]; size: readonly [number, number, number] }): boolean {
  const mixer = new AnimationMixer(gltf.scene);
  const box = new Box3();
  const center = new Vector3(...frame.center);
  const half = new Vector3(...frame.size).multiplyScalar(0.5);
  const allowed = new Box3(center.clone().sub(half), center.clone().add(half));
  try {
    for (const clip of gltf.animations) {
      const action = mixer.clipAction(clip);
      action.play();
      const steps = Math.max(1, Math.ceil(clip.duration * 30));
      for (let index = 0; index <= steps; index += 1) {
        mixer.setTime((clip.duration * index) / steps);
        box.setFromObject(gltf.scene);
        if (!allowed.containsBox(box)) return false;
      }
      action.stop();
    }
    return true;
  } finally {
    mixer.stopAllAction();
  }
}
