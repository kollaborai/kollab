import { readFile } from "node:fs/promises";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AnimationClip, AnimationMixer, BufferGeometry, Mesh, MeshBasicMaterial, Scene, Texture, LoopOnce, LoopRepeat } from "three";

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
    setPixelRatio() {} setClearColor() {} setSize() {} setViewport() {} setScissorTest() {} clear() {} render() {}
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

describe("mascot round 2 regressions", () => {
  it("keeps equal-priority live views stable and preempts only for higher priority", async () => {
    const { MascotScheduler } = await vi.importActual<typeof import("../src/components/mascots/scheduler")>("../src/components/mascots/scheduler");
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("document", { hidden: false, addEventListener() {}, removeEventListener() {} });
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => { frames.push(cb); return frames.length; });
    vi.stubGlobal("cancelAnimationFrame", () => {});
    const scheduler = new MascotScheduler();
    const views = Array.from({ length: 5 }, () => ({ visible: true, live: true, reducedMotion: false, priority: 0, lastFrameAt: 0, draw: vi.fn() }));
    views.forEach((view) => scheduler.register(view));
    for (let t = 100; t <= 500; t += 50) frames.shift()!(t);
    expect(views.map((view) => view.draw.mock.calls.length)).toEqual([9, 9, 9, 9, 0]);
    views[4].priority = 1; frames.shift()!(550);
    expect(views[4].draw).toHaveBeenCalledTimes(1);
    views[4].visible = false; frames.shift()!(600);
    expect(views[3].draw).toHaveBeenCalledTimes(10);
    scheduler.dispose();
  });
  it("changes same-clip loop mode without resetting and resumes a clamped shot", async () => {
    const selected = { ...character, visual: { ...character.visual, activities: { idle: { clip: "Idle", loop: true }, speaking: { clip: "Idle", loop: false } } } };
    const clipAction = vi.spyOn(AnimationMixer.prototype, "clipAction");
    const pending = mountThree(canvas(), selected, undefined, "idle", loader, 0, { render() {} });
    await finishParse(); const instance = (await pending)!;
    const action = clipAction.mock.results[0].value;
    for (let i = 0; i < 4; i++) instance.draw(i, 0.1);
    const before = action.time;
    instance.updateActivity("speaking", 400);
    expect(action.loop).toBe(LoopOnce); expect(action.time).toBeCloseTo(before); expect(action.clampWhenFinished).toBe(true);
    for (let i = 0; i < 8; i++) instance.draw(500 + i, 0.1);
    expect(action.paused).toBe(true); expect(action.time).toBeCloseTo(1);
    instance.updateActivity("idle", 1400);
    expect(action.loop).toBe(LoopRepeat); expect(action.paused).toBe(false);
    instance.draw(1500, 0.1); expect(action.time).toBeLessThan(1);
    instance.dispose();
  });
  it("renders a 3D still with a hat while four live slots are occupied", async () => {
    const part: any = { id: "hat", kind: "part", slot: "hat", profile: "hat", visual: { format: "mesh3d", model: "hat.glb" } };
    const selected = { ...character, slots: { hat: { format: "mesh3d", profile: "hat", anchor: "head" } } };
    const live = Array.from({ length: 4 }, () => mountHost(canvas(), input(), loader));
    state.observers.forEach((o) => o.set(true)); await flush();
    for (let i = 0; i < 4; i++) await finishParse();
    const c = canvas(); const still = mountHost(c, { ...input("idle", selected), appearance: { character: selected, parts: { hat: part } }, presentation: { live: false, reducedMotion: false } }, loader);
    state.observers[4].set(true); await flush();
    expect(state.parses).toHaveLength(1);
    const model = gltf(); model.scene.name = "head"; await finishParse(model);
    const hat = gltf(); hat.animations = []; await finishParse(hat);
    expect(c.ctx.drawImage).toHaveBeenCalledTimes(2);
    still.dispose(); live.forEach((host) => host.dispose());
  });
  it("draws the first idle frame and selected overlay for a 2D still", async () => {
    const shape = (fill: string) => ({ shape: "ellipse", cx: 0, cy: 0, rx: 1, ry: 1, fill });
    const selected = { ...character, slots: { hat: { format: "overlay2d", profile: "hat", anchor: "head", layer: "front" } }, visual: { format: "frames2d", defaultAnchors: { head: [0.5, 0.5, 0, 1] }, activities: { idle: { loop: true, frames: [{ durationMs: 100, shapes: [shape("body")] }, { durationMs: 100, shapes: [shape("later")] }] } } } };
    const hat = { id: "hat", kind: "part", slot: "hat", profile: "hat", visual: { format: "overlay2d", poses: { default: [shape("hat")] } } };
    const c = canvas(); const colors: string[] = []; c.ctx.ellipse = vi.fn(); c.ctx.fill = () => colors.push(c.ctx.fillStyle);
    const host = mountHost(c, { ...input("typing", selected), appearance: { character: selected, parts: { hat } }, presentation: { live: false, reducedMotion: false } }, loader);
    state.observers[0].set(true); await flush();
    expect(colors).toEqual(["body", "hat"]); host.dispose();
  });
  // Clean-room review round 3, on aa8b54292: a 3D host waiting for a model slot took draw turns from loaded hosts.
  it("a 3D host is ready to draw only once its model is mounted", async () => {
    const host = mountHost(canvas(), input(), loader);
    state.observers[0].set(true); await flush();
    expect(state.views[0].ready).toBe(false);
    await finishParse();
    expect(state.views[0].ready).toBe(true);
    host.dispose();
  });
  it("closes bitmap textures belonging to both character and wearable once", async () => {
    class Bitmap { close = vi.fn(); }
    vi.stubGlobal("ImageBitmap", Bitmap);
    const bodyImage = new Bitmap(); const hatImage = new Bitmap();
    const part: any = { id: "hat", kind: "part", slot: "hat", profile: "hat", visual: { format: "mesh3d", model: "hat.glb" } };
    const selected = { ...character, slots: { hat: { format: "mesh3d", profile: "hat", anchor: "head" } } };
    const pending = mountThree(canvas(), selected, { hat: part }, "idle", loader, 0, { render() {} });
    const model = gltf(); model.scene.name = "head"; (model.scene.children[0] as Mesh).material = new MeshBasicMaterial({ map: new Texture(bodyImage as any) });
    await finishParse(model);
    const hat = gltf(); hat.animations = []; (hat.scene.children[0] as Mesh).material = new MeshBasicMaterial({ map: new Texture(hatImage as any) });
    await finishParse(hat); const instance = (await pending)!; instance.dispose(); instance.dispose();
    expect(bodyImage.close).toHaveBeenCalledTimes(1); expect(hatImage.close).toHaveBeenCalledTimes(1);
  });
});
