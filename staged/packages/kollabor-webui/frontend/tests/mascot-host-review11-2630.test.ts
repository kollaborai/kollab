// Clean-room review round 11, on d09a9ffe4.
import { describe, expect, it } from "vitest";
import { Bone, BufferAttribute, BufferGeometry, Float32BufferAttribute, Group, Matrix4, MeshBasicMaterial, Scene, Skeleton, SkinnedMesh } from "three";
import type { GLTF } from "three/addons/loaders/GLTFLoader.js";
import { bindSkinnedAttachment } from "../src/components/mascots/skinned-attachment";

// A joint that also carries the skinned mesh, with two primitives, as GLTFLoader leaves it: Bone (the node) ->
// Group (the mesh) -> one SkinnedMesh per primitive. Only the Bone holds the node index.
function skinOnJoint(jointNames: string[]) {
  const scene = new Scene();
  const bones = jointNames.map((name) => { const bone = new Bone(); bone.name = name; scene.add(bone); return bone; });
  const skeleton = new Skeleton(bones, bones.map(() => new Matrix4()));
  const meshGroup = new Group();
  const primitives = [0, 1].map(() => {
    const geometry = new BufferGeometry();
    geometry.setAttribute("position", new Float32BufferAttribute([1, 0, 0], 3));
    geometry.setAttribute("skinIndex", new BufferAttribute(new Uint16Array([0, 0, 0, 0]), 4));
    geometry.setAttribute("skinWeight", new Float32BufferAttribute([1, 0, 0, 0], 4));
    const mesh = new SkinnedMesh(geometry, new MeshBasicMaterial());
    mesh.bind(skeleton, new Matrix4());
    meshGroup.add(mesh);
    return mesh;
  });
  const owner = bones[jointNames.indexOf("Root")]!;
  owner.add(meshGroup);
  const nodes: Array<Record<string, unknown>> = jointNames.map((name) => ({ name, translation: [0, 0, 0], rotation: [0, 0, 0, 1], scale: [1, 1, 1] }));
  nodes[jointNames.indexOf("Root")]!.mesh = 0;
  nodes[jointNames.indexOf("Root")]!.skin = 0;
  const associations = new Map<object, Record<string, number>>([
    ...bones.map((bone, index): [object, Record<string, number>] => [bone, { nodes: index }]),
    [meshGroup, { meshes: 0 }],
    ...primitives.map((mesh, index): [object, Record<string, number>] => [mesh, { meshes: 0, primitives: index }]),
  ]);
  const gltf = { scene, scenes: [scene], animations: [], parser: { json: { nodes, skins: [{ name: "WalkerSkin", joints: jointNames.map((_, index) => index) }] }, associations } };
  return { gltf: gltf as unknown as GLTF, primitives };
}

describe("mascot round 11", () => {
  it("binds clothing whose skinned mesh, with two materials, sits on one of its joints", () => {
    const body = skinOnJoint(["Root", "Joint"]);
    const clothing = skinOnJoint(["Joint", "Root"]);
    bindSkinnedAttachment(body.gltf, clothing.gltf, "WalkerSkin");
    for (const mesh of clothing.primitives) {
      expect(mesh.skeleton).toBe(body.primitives[0]!.skeleton);
      expect(mesh.geometry.getAttribute("skinIndex").getComponent(0, 0)).toBe(1);
    }
  });
});
