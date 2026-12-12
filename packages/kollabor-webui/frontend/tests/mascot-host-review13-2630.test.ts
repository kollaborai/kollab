// Clean-room review round 13, on aad377616.
import { describe, expect, it } from "vitest";
import { Bone, BufferAttribute, BufferGeometry, Float32BufferAttribute, Matrix4, MeshBasicMaterial, Scene, Skeleton, SkinnedMesh } from "three";
import type { GLTF } from "three/addons/loaders/GLTFLoader.js";
import { bindSkinnedAttachment } from "../src/components/mascots/skinned-attachment";

// The engine takes any non-empty skin or joint name, spaces included.
function skin(skinName: string, jointNames: string[]) {
  const scene = new Scene();
  const bones = jointNames.map(() => { const bone = new Bone(); scene.add(bone); return bone; });
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute([1, 0, 0], 3));
  geometry.setAttribute("skinIndex", new BufferAttribute(new Uint16Array([0, 0, 0, 0]), 4));
  geometry.setAttribute("skinWeight", new Float32BufferAttribute([1, 0, 0, 0], 4));
  const mesh = new SkinnedMesh(geometry, new MeshBasicMaterial());
  mesh.bind(new Skeleton(bones, bones.map(() => new Matrix4())), new Matrix4());
  scene.add(mesh);
  const nodes: Array<Record<string, unknown>> = jointNames.map((name) => ({ name, translation: [0, 0, 0], rotation: [0, 0, 0, 1], scale: [1, 1, 1] }));
  nodes.push({ name: "Body", skin: 0 });
  const associations = new Map<object, { nodes: number }>([[mesh, { nodes: jointNames.length }], ...bones.map((bone, index): [object, { nodes: number }] => [bone, { nodes: index }])]);
  const gltf = { scene, scenes: [scene], animations: [], parser: { json: { nodes, skins: [{ name: skinName, joints: jointNames.map((_, index) => index) }] }, associations } };
  return { gltf: gltf as unknown as GLTF, mesh };
}

describe("mascot round 13", () => {
  it("binds clothing whose skin and joint names are only spaces, as the engine allows", () => {
    const body = skin(" ", [" ", "Root"]);
    const clothing = skin(" ", ["Root", " "]);
    bindSkinnedAttachment(body.gltf, clothing.gltf, " ");
    expect(clothing.mesh.skeleton).toBe(body.mesh.skeleton);
    expect(clothing.mesh.geometry.getAttribute("skinIndex").getComponent(0, 0)).toBe(1);
  });

  it("still refuses an empty skin name", () => {
    const body = skin("", ["Root"]);
    const clothing = skin("", ["Root"]);
    expect(() => bindSkinnedAttachment(body.gltf, clothing.gltf, "")).toThrow();
  });
});
