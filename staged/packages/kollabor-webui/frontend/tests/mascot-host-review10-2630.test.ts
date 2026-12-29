// Clean-room review round 10, on 8e662de80.
import { describe, expect, it } from "vitest";
import { Bone, BufferAttribute, BufferGeometry, Float32BufferAttribute, Group, Matrix4, MeshBasicMaterial, Scene, Skeleton, SkinnedMesh } from "three";
import type { GLTF } from "three/addons/loaders/GLTFLoader.js";
import { bindSkinnedAttachment } from "../src/components/mascots/skinned-attachment";

// A skinned node with two primitives (two materials), as GLTFLoader leaves it: the node becomes a Group holding the
// node index, and each primitive is a SkinnedMesh child that holds only its mesh and primitive index.
function twoPrimitiveSkin(jointNames: string[]) {
  const scene = new Scene();
  const bones = jointNames.map((name) => { const bone = new Bone(); bone.name = name; scene.add(bone); return bone; });
  const skeleton = new Skeleton(bones, bones.map(() => new Matrix4()));
  const node = new Group();
  const primitives = [0, 1].map(() => {
    const geometry = new BufferGeometry();
    geometry.setAttribute("position", new Float32BufferAttribute([1, 0, 0], 3));
    geometry.setAttribute("skinIndex", new BufferAttribute(new Uint16Array([0, 0, 0, 0]), 4));
    geometry.setAttribute("skinWeight", new Float32BufferAttribute([1, 0, 0, 0], 4));
    const mesh = new SkinnedMesh(geometry, new MeshBasicMaterial());
    mesh.bind(skeleton, new Matrix4());
    node.add(mesh);
    return mesh;
  });
  scene.add(node);
  const nodes: Array<Record<string, unknown>> = jointNames.map((name) => ({ name, translation: [0, 0, 0], rotation: [0, 0, 0, 1], scale: [1, 1, 1] }));
  nodes.push({ name: "Body", mesh: 0, skin: 0 });
  const associations = new Map<object, Record<string, number>>([
    ...bones.map((bone, index): [object, Record<string, number>] => [bone, { nodes: index }]),
    [node, { meshes: 0, nodes: jointNames.length }],
    ...primitives.map((mesh, index): [object, Record<string, number>] => [mesh, { meshes: 0, primitives: index }]),
  ]);
  const gltf = { scene, scenes: [scene], animations: [], parser: { json: { nodes, skins: [{ name: "WalkerSkin", joints: jointNames.map((_, index) => index) }] }, associations } };
  return { gltf: gltf as unknown as GLTF, primitives };
}

describe("mascot round 10", () => {
  it("binds clothing with two materials to a body with two materials", () => {
    const body = twoPrimitiveSkin(["Root", "Joint"]);
    const clothing = twoPrimitiveSkin(["Joint", "Root"]);
    bindSkinnedAttachment(body.gltf, clothing.gltf, "WalkerSkin");
    for (const mesh of clothing.primitives) {
      expect(mesh.skeleton).toBe(body.primitives[0]!.skeleton);
      expect(mesh.geometry.getAttribute("skinIndex").getComponent(0, 0)).toBe(1);
    }
  });
});
