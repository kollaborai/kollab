import { readFile } from "node:fs/promises";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AnimationClip, AnimationMixer, BufferGeometry, Mesh, MeshBasicMaterial, Scene } from "three";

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

describe("mascot review regressions", () => {
  it("A: leaving view releases the live slot for a fifth host and returning reacquires it", async () => {
    const hosts = Array.from({ length: 5 }, () => mountHost(canvas(), input(), loader));
    for (const observer of state.observers) observer.set(true);
    await flush();
    for (let i = 0; i < 4; i++) await finishParse();
    expect(state.parses).toHaveLength(0);
    state.observers[0].set(false); await flush();
    expect(state.parses).toHaveLength(1);
    await finishParse();
    state.observers[4].set(false); state.observers[0].set(true); await flush();
    expect(state.parses).toHaveLength(1);
    await finishParse();
    hosts.forEach((host) => host.dispose());
  });
  it("B: a pending load mounts the latest activity and discards superseded selections", async () => {
    const spy = vi.spyOn(AnimationMixer.prototype, "clipAction");
    const host = mountHost(canvas(), input(), loader); state.observers[0].set(true); await flush();
    host.update(input("typing")); await finishParse();
    expect(spy.mock.calls.at(-1)?.[0]).toMatchObject({ name: "Work" });
    const newer = { ...character, id: "new" };
    host.update(input("idle", newer)); await flush();
    const obsolete = gltf(); const dispose = vi.spyOn(obsolete.geometry, "dispose");
    host.update(input("idle", { ...newer, id: "newest" })); await flush();
    await finishParse(obsolete); await finishParse();
    expect(dispose).toHaveBeenCalled(); host.dispose();
  });
  it("C: context loss keeps the owner and restores every visible instance", async () => {
    const spy = vi.spyOn(AnimationMixer.prototype, "clipAction");
    const hosts = [mountHost(canvas(), input(), loader), mountHost(canvas(), input("typing"), loader)];
    state.observers.forEach((o) => o.set(true)); await flush(); await finishParse(); await finishParse();
    expect(state.renderers).toHaveLength(1);
    const owner = state.renderers[0];
    owner.canvas.dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
    hosts[1].update(input("reading", { ...character, id: "updated" }));
    state.views.forEach((view) => view.draw(10, 0.1));
    expect(owner.dispose).not.toHaveBeenCalled(); expect(owner.forceContextLoss).not.toHaveBeenCalled();
    owner.canvas.dispatchEvent(new Event("webglcontextrestored")); await flush();
    expect(state.parses).toHaveLength(2); await finishParse(); await finishParse();
    expect(spy.mock.calls.at(-1)?.[0]).toMatchObject({ name: "Work" });
    hosts.forEach((host) => host.dispose());
  });
  it("D: activities resolving to the same clip do not reset or crossfade it", async () => {
    const reset = vi.spyOn((await import("three")).AnimationAction.prototype, "reset");
    const fade = vi.spyOn((await import("three")).AnimationAction.prototype, "crossFadeFrom");
    const pending = mountThree(canvas(), character, undefined, "typing", loader, 0, { render() {} });
    await finishParse(); const instance = (await pending)!;
    reset.mockClear(); fade.mockClear(); instance.updateActivity("reading", 10);
    expect(reset).not.toHaveBeenCalled(); expect(fade).not.toHaveBeenCalled(); instance.dispose();
  });
  it("E: abort releases a pending model slot and disposes a late parsed model", async () => {
    const controllers = Array.from({ length: 4 }, () => new AbortController());
    const pending = controllers.map((c) => mountThree(canvas(), character, undefined, "idle", loader, 0, { render() {} }, { signal: c.signal }));
    await flush(); expect(state.parses).toHaveLength(4);
    const fifth = mountThree(canvas(), character, undefined, "idle", loader, 0, { render() {} }); await flush();
    controllers[0].abort(); await flush(); expect(state.parses).toHaveLength(5);
    const late = gltf(); const dispose = vi.spyOn(late.geometry, "dispose");
    state.parses.shift()!(late); await flush(); expect(dispose).toHaveBeenCalled();
    for (const c of controllers) c.abort();
    while (state.parses.length) state.parses.shift()!(gltf()); await flush();
    (await fifth)?.dispose(); (await Promise.all(pending)).forEach((instance) => instance?.dispose());
  });
  it("E: rejected parsed models are disposed", async () => {
    const pending = mountThree(canvas(), character, undefined, "idle", loader, 0, { render() {} });
    const model = gltf(21); const dispose = vi.spyOn(model.geometry, "dispose"); await finishParse(model);
    expect(await pending).toBeNull(); expect(dispose).toHaveBeenCalled();
  });
  it("E: abort during a wearable load releases the slot and disposes both models", async () => {
    const part: any = { id: "hat", kind: "part", slot: "hat", profile: "hat", visual: { format: "mesh3d", model: "hat.glb" } };
    const withSlot = { ...character, slots: { hat: { format: "mesh3d", profile: "hat", anchor: "head" } } };
    const gate = deferred<ArrayBuffer>();
    const partLoader = (item: any) => item === part ? gate.promise : Promise.resolve(bytes);
    const controller = new AbortController();
    const pending = mountThree(canvas(), withSlot, { hat: part }, "idle", partLoader, 0, { render() {} }, { signal: controller.signal });
    const model = gltf(); const dispose = vi.spyOn(model.geometry, "dispose"); await finishParse(model);
    controller.abort(); await flush(); expect(dispose).toHaveBeenCalled();
    gate.resolve(bytes); await flush();
    expect(state.parses).toHaveLength(0);
    expect(await pending).toBeNull();
  });
  it("F: offline without a 2D animation draws the still", async () => {
    const twoD = { ...character, visual: { format: "frames2d", defaultAnchors: {}, activities: { idle: { loop: true, frames: [{ durationMs: 100, shapes: [] }] } } } };
    const c = canvas(); const host = mountHost(c, input("idle", twoD), loader); state.observers[0].set(true); await flush();
    state.views[0].draw(1, 0.1); c.ctx.drawImage.mockClear(); host.update(input("offline", twoD)); state.views[0].draw(2, 0.1);
    expect(c.ctx.drawImage).toHaveBeenCalled(); host.dispose();
  });
});
