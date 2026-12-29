// Clean-room review round 9, on c87e1f725.
import { readFile } from "node:fs/promises";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AnimationClip, BufferGeometry, Mesh, MeshBasicMaterial, Object3D, Scene } from "three";

const state = vi.hoisted(() => ({ views: [] as any[], observers: [] as any[], renderers: [] as any[], parses: [] as any[] }));
vi.mock("../src/components/mascots/scheduler", () => ({
  acquireMascotScheduler: () => ({ scheduler: { register: (view: any) => { state.views.push(view); return () => {}; }, requestFrame() {} }, release() {} }),
}));
vi.mock("three/addons/loaders/GLTFLoader.js", () => ({
  GLTFLoader: class { parse(_bytes: unknown, _path: unknown, resolve: any) { state.parses.push(resolve); } },
}));
vi.mock("three", async (original) => ({
  ...(await original<typeof import("three")>()),
  WebGLRenderer: class {
    canvas: any; dispose = vi.fn(); forceContextLoss = vi.fn();
    constructor(options: any) { this.canvas = options.canvas; state.renderers.push(this); }
    pixelRatio = 1; setPixelRatio(ratio: number) { this.pixelRatio = ratio; } setClearColor() {} setSize() {} setViewport() {} setScissorTest() {} clear() {} render() {}
  },
}));

const flush = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };
const deferred = <T,>() => { let resolve!: (value: T) => void; const promise = new Promise<T>((r) => { resolve = r; }); return { promise, resolve }; };
const gltf = (duration = 1) => {
  const scene = new Scene();
  const geometry = new BufferGeometry();
  scene.add(new Mesh(geometry, new MeshBasicMaterial()));
  return { scene, animations: [new AnimationClip("Idle", duration, []), new AnimationClip("Work", 1, [])], geometry };
};
const character: any = { id: "test", revision: "1", source: "local", kind: "character", visual: { format: "gltf", frame: { center: [0, 0, 0], size: [1, 1, 1] }, activities: { idle: { clip: "Idle", loop: true }, working: { clip: "Work", loop: true } } } };
const input = (activity: any = "idle", selected = character): any => ({ appearance: { character: selected }, activity, presentation: { live: true, reducedMotion: false }, viewport: { width: 50, height: 50 } });
let bytes: ArrayBuffer;
let windowTarget: EventTarget;
let canvas: () => any;
let mountHost: typeof import("../src/components/mascots/host").mountMascotHost;
let mountThree: typeof import("../src/components/mascots/three-host").mountThreeMascot;

beforeEach(async () => {
  vi.resetModules();
  state.views.length = state.observers.length = state.renderers.length = state.parses.length = 0;
  const file = await readFile("../../../bundles/mascots/examples/clay-walker/body.glb");
  bytes = file.buffer.slice(file.byteOffset, file.byteOffset + file.byteLength) as ArrayBuffer;
  windowTarget = new EventTarget();
  Object.assign(windowTarget, { devicePixelRatio: 1 });
  canvas = () => {
    const c: any = new EventTarget();
    c.width = c.height = c.clientWidth = c.clientHeight = 50; c.dataset = {};
    c.ctx = { setTransform: vi.fn(), clearRect: vi.fn(), drawImage: vi.fn(), save: vi.fn(), restore: vi.fn(), translate: vi.fn(), rotate: vi.fn(), scale: vi.fn(), beginPath: vi.fn(), fill: vi.fn() };
    c.getContext = () => c.ctx;
    return c;
  };
  vi.stubGlobal("window", windowTarget);
  vi.stubGlobal("document", { createElement: () => canvas() });
  vi.stubGlobal("IntersectionObserver", class {
    callback: any; constructor(callback: any) { this.callback = callback; state.observers.push(this); }
    observe(target: any) { this.target = target; } target: any; disconnect() {}
    set(visible: boolean) { this.callback([{ target: this.target, isIntersecting: visible }]); }
  });
  vi.stubGlobal("Image", class { src = ""; naturalWidth = 1; naturalHeight = 1; decode() { return Promise.resolve(); } });
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:poster");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  ({ mountMascotHost: mountHost } = await import("../src/components/mascots/host"));
  ({ mountThreeMascot: mountThree } = await import("../src/components/mascots/three-host"));
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });
const loader = async (_item: any, role: string) => role === "poster" ? new Blob(["p"], { type: "image/png" }) : bytes;
async function finishParse(value = gltf()) { await flush(); const resolve = state.parses.shift(); expect(resolve).toBeTypeOf("function"); resolve(value); await flush(); return value; }

// The same GLB without its optional top-level "scene": glTF then shows scene 0.
function withoutDefaultScene(glb: ArrayBuffer): ArrayBuffer {
  const view = new DataView(glb);
  const jsonLength = view.getUint32(12, true);
  const json = JSON.parse(new TextDecoder().decode(new Uint8Array(glb, 20, jsonLength)));
  delete json.scene;
  let text = JSON.stringify(json);
  while (text.length % 4) text += " ";
  const chunk = new TextEncoder().encode(text);
  const rest = new Uint8Array(glb, 20 + jsonLength);
  const out = new Uint8Array(20 + chunk.length + rest.length);
  out.set(new Uint8Array(glb, 0, 12));
  const outView = new DataView(out.buffer);
  outView.setUint32(8, out.length, true);
  outView.setUint32(12, chunk.length, true);
  outView.setUint32(16, 0x4e4f534a, true);
  out.set(chunk, 20);
  out.set(rest, 20 + chunk.length);
  return out.buffer;
}

describe("mascot round 9", () => {
  it("a 2D character with no pose for offline lets go of its animation slot", async () => {
    const still: any = { ...character, visual: { format: "frames2d", defaultAnchors: {}, activities: { idle: { loop: true, frames: [{ durationMs: 100, shapes: [] }] } } } };
    const host = mountHost(canvas(), input("offline", still), loader);
    state.observers[0].set(true); await flush();
    const view = state.views[0];
    view.draw(1000, 0.1);
    expect(view.live).toBe(false);
    host.update(input("idle", still));
    expect(view.live).toBe(true);
    host.dispose();
  });

  it("loads a character whose file leaves out its default scene", async () => {
    const pending = mountThree(canvas(), character, {}, "idle", async () => withoutDefaultScene(bytes), 0, { render() {} });
    await finishParse();
    expect(await pending).not.toBeNull();
  });

  it("puts on a rigid part whose file leaves out its default scene", async () => {
    const part: any = { id: "hat", kind: "part", slot: "hat", profile: "hat", visual: { format: "mesh3d", model: "hat.glb" } };
    const selected = { ...character, slots: { hat: { format: "mesh3d", profile: "hat", anchor: "head" } } };
    const files = async (item: any, role: string) => item.kind === "part" ? withoutDefaultScene(bytes) : loader(item, role);
    const pending = mountThree(canvas(), selected, { hat: part }, "idle", files, 0, { render() {} });
    // As GLTFLoader leaves it: the anchor node keeps its node index.
    const model: any = gltf(); const anchor = new Object3D(); anchor.name = "head"; model.scene.add(anchor);
    model.parser = { json: { nodes: [{ name: "head" }] }, associations: new Map([[anchor, { nodes: 0 }]]) };
    await finishParse(model);
    const hat = gltf(); hat.animations = []; await finishParse(hat);
    expect(anchor.children).toContain(hat.scene);
    (await pending)?.dispose();
  });
});
