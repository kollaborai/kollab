// Clean-room review round 8, on 85a46766f: the catalog-to-host contract.
import { readFile } from "node:fs/promises";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AnimationClip, Bone, BufferAttribute, BufferGeometry, Float32BufferAttribute, Matrix4, Mesh, MeshBasicMaterial, Object3D, Scene, Skeleton, SkinnedMesh } from "three";
import type { GLTF } from "three/addons/loaders/GLTFLoader.js";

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

// A model as GLTFLoader leaves it: each node object is renamed the loader's way ("Head Anchor" becomes "Head_Anchor")
// and keeps its node index in parser.associations.
function loaded(scene: Scene, nodes: { name: string; object: Object3D }[], extra: Record<string, unknown> = {}) {
  const loadedName = (name: string) => name.replace(/\s/g, "_");
  nodes.forEach(({ name, object }) => { object.name = loadedName(name); });
  return {
    scene, scenes: [scene], animations: [] as AnimationClip[],
    parser: { json: { nodes: nodes.map(({ name }) => ({ name })), ...extra }, associations: new Map(nodes.map(({ object }, index) => [object, { nodes: index }])) },
  };
}

function skinned(jointNames: string[]) {
  const scene = new Scene();
  const bones = jointNames.map(() => new Bone());
  bones.forEach((bone) => scene.add(bone));
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute([1, 0, 0], 3));
  geometry.setAttribute("skinIndex", new BufferAttribute(new Uint16Array([0, 0, 0, 0]), 4));
  geometry.setAttribute("skinWeight", new Float32BufferAttribute([1, 0, 0, 0], 4));
  const mesh = new SkinnedMesh(geometry, new MeshBasicMaterial());
  mesh.bind(new Skeleton(bones, bones.map(() => new Matrix4())), new Matrix4());
  scene.add(mesh);
  const model = loaded(scene, [...jointNames.map((name, index) => ({ name, object: bones[index]! as Object3D })), { name: "Body", object: mesh }], {
    skins: [{ name: "WalkerSkin", joints: jointNames.map((_, index) => index) }],
  });
  (model.parser.json.nodes as Record<string, unknown>[])[jointNames.length]!.skin = 0;
  return { gltf: model as unknown as GLTF, mesh };
}

describe("mascot round 8: parts the catalog accepts", () => {
  const part: any = { id: "hat", kind: "part", slot: "hat", profile: "hat", visual: { format: "mesh3d", model: "hat.glb" } };

  it("a rigid part sits on an anchor whose name the loader changed", async () => {
    const selected = { ...character, slots: { hat: { format: "mesh3d", profile: "hat", anchor: "Head Anchor" } } };
    const pending = mountThree(canvas(), selected, { hat: part }, "idle", loader, 0, { render() {} });
    const anchor = new Object3D();
    const scene = new Scene(); scene.add(anchor); scene.add(new Mesh(new BufferGeometry(), new MeshBasicMaterial()));
    const model = { ...loaded(scene, [{ name: "Head Anchor", object: anchor }]), animations: gltf().animations };
    await finishParse(model as any);
    const hat = gltf(); hat.animations = []; await finishParse(hat);
    expect(anchor.children).toContain(hat.scene);
    (await pending)?.dispose();
  });

  it("a rigid part whose file also holds an animation still sits on its anchor", async () => {
    const selected = { ...character, slots: { hat: { format: "mesh3d", profile: "hat", anchor: "head" } } };
    const pending = mountThree(canvas(), selected, { hat: part }, "idle", loader, 0, { render() {} });
    const anchor = new Object3D();
    const scene = new Scene(); scene.add(anchor); scene.add(new Mesh(new BufferGeometry(), new MeshBasicMaterial()));
    const model = { ...loaded(scene, [{ name: "head", object: anchor }]), animations: gltf().animations };
    await finishParse(model as any);
    const hat = gltf(); hat.animations = [new AnimationClip("Spin", 1, [])]; await finishParse(hat);
    expect(anchor.children).toContain(hat.scene);
    (await pending)?.dispose();
  });

  it("skinned clothing binds when its joint names have spaces the loader replaced", async () => {
    const { bindSkinnedAttachment } = await import("../src/components/mascots/skinned-attachment");
    const body = skinned(["Root", "Upper Arm"]);
    const clothing = skinned(["Upper Arm", "Root"]);
    bindSkinnedAttachment(body.gltf, clothing.gltf, "WalkerSkin");
    expect(clothing.mesh.skeleton).toBe(body.mesh.skeleton);
  });
});
