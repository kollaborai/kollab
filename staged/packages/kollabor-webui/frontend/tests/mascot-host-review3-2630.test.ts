// Clean-room review round 3, on aa8b54292.
import { afterEach, describe, expect, it, vi } from "vitest";
import { Bone, BufferAttribute, BufferGeometry, Float32BufferAttribute, Matrix4, MeshBasicMaterial, Scene, Skeleton, SkinnedMesh } from "three";
import type { GLTF } from "three/addons/loaders/GLTFLoader.js";
import { MascotScheduler } from "../src/components/mascots/scheduler";
import { bindSkinnedAttachment } from "../src/components/mascots/skinned-attachment";

function skin(jointNames: string[]) {
  const scene = new Scene();
  const bones = jointNames.map((name) => { const bone = new Bone(); bone.name = name; scene.add(bone); return bone; });
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute([1, 0, 0], 3));
  geometry.setAttribute("skinIndex", new BufferAttribute(new Uint16Array([0, 0, 0, 0]), 4));
  geometry.setAttribute("skinWeight", new Float32BufferAttribute([1, 0, 0, 0], 4));
  const mesh = new SkinnedMesh(geometry, new MeshBasicMaterial());
  mesh.bind(new Skeleton(bones, jointNames.map(() => new Matrix4())), new Matrix4());
  scene.add(mesh);
  const nodes: Array<Record<string, unknown>> = jointNames.map((name) => ({ name, translation: [0, 0, 0], rotation: [0, 0, 0, 1], scale: [1, 1, 1] }));
  nodes.push({ name: "Mesh", skin: 0 });
  const gltf = {
    scene, scenes: [scene], animations: [],
    parser: { json: { nodes, skins: [{ name: "WalkerSkin", joints: jointNames.map((_, index) => index) }] }, associations: new Map<object, { nodes: number }>([[mesh, { nodes: jointNames.length }], ...bones.map((bone, index): [object, { nodes: number }] => [bone, { nodes: index }])]) },
  };
  return { gltf: gltf as unknown as GLTF, mesh };
}

afterEach(() => { vi.unstubAllGlobals(); });

describe("mascot round 3 regressions", () => {
  it("never gives a draw turn to a view that cannot draw yet, and lets it in once it can", () => {
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("document", { hidden: false, addEventListener() {}, removeEventListener() {} });
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => { frames.push(cb); return frames.length; });
    vi.stubGlobal("cancelAnimationFrame", () => {});
    const scheduler = new MascotScheduler();
    const loaded = Array.from({ length: 4 }, () => ({ visible: true, live: true, reducedMotion: false, priority: 0, lastFrameAt: 0, ready: true, draw: vi.fn() }));
    // A higher-priority 3D host still waiting for a model slot.
    const waiting = { visible: true, live: true, reducedMotion: false, priority: 1, lastFrameAt: 0, ready: false, draw: vi.fn() };
    [...loaded, waiting].forEach((view) => scheduler.register(view));
    for (let t = 100; t <= 300; t += 50) frames.shift()!(t);
    expect(loaded.map((view) => view.draw.mock.calls.length)).toEqual([5, 5, 5, 5]);
    expect(waiting.draw).not.toHaveBeenCalled();
    waiting.ready = true;
    scheduler.requestFrame();
    frames.shift()!(350);
    expect(waiting.draw).toHaveBeenCalledTimes(1);
    scheduler.dispose();
  });

  it("disposes a skinned wearable's original geometry and skeleton when it is rebound", () => {
    const character = skin(["Root", "Joint"]);
    const clothing = skin(["Joint", "Root"]);
    const geometryDispose = vi.spyOn(clothing.mesh.geometry, "dispose");
    const skeletonDispose = vi.spyOn(clothing.mesh.skeleton, "dispose");
    bindSkinnedAttachment(character.gltf, clothing.gltf, "WalkerSkin");
    expect(clothing.mesh.skeleton).toBe(character.mesh.skeleton);
    expect(geometryDispose).toHaveBeenCalledTimes(1);
    expect(skeletonDispose).toHaveBeenCalledTimes(1);
  });
});
