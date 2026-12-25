// Clean-room review round 6, on 8a5bd05a8.
import { readFile } from "node:fs/promises";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AnimationAction, AnimationClip, AnimationMixer, BufferGeometry, Mesh, MeshBasicMaterial, Scene, Texture, LoopOnce, LoopRepeat } from "three";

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

describe("mascot round 6 regressions", () => {
  it("the camera's clip range covers the largest frame the catalog accepts", async () => {
    const huge = { ...character, visual: { ...character.visual, frame: { center: [0, 0, 0], size: [100, 100, 100] } } };
    let seen: any = null;
    const pending = mountThree(canvas(), huge, undefined, "idle", loader, 0, { render(_scene: any, camera: any) { seen = camera; } });
    await finishParse(); const instance = (await pending)!;
    instance.draw(0, 0.016);
    expect(seen).not.toBeNull();
    const distance = seen.position.length();
    expect(seen.far).toBeGreaterThanOrEqual(distance + 50);
    expect(seen.near).toBeLessThanOrEqual(distance - 50);
    expect(seen.near).toBeGreaterThan(0);
    instance.dispose();
  });
});
