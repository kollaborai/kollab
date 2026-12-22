import {
  Mesh,
  SkinnedMesh,
  type BufferAttribute,
  type Object3D,
  type Skeleton,
} from "three";
import type { GLTF } from "three/addons/loaders/GLTFLoader.js";

type JsonNode = {
  name?: string;
  matrix?: number[];
  translation?: number[];
  rotation?: number[];
  scale?: number[];
  skin?: number;
};
type JsonSkin = { name?: string; joints?: number[] };
type SkinDocument = { nodes?: JsonNode[]; skins?: JsonSkin[] };
type Association = { nodes?: number };

const REL_TOLERANCE = 1e-5;
const ABS_TOLERANCE = 1e-5;

function closeNumber(a: number, b: number): boolean {
  return Number.isFinite(a) && Number.isFinite(b)
    && Math.abs(a - b) <= Math.max(ABS_TOLERANCE, REL_TOLERANCE * Math.max(Math.abs(a), Math.abs(b)));
}

function sameNumbers(a: readonly number[], b: readonly number[]): boolean {
  return a.length === b.length && a.every((value, index) => closeNumber(value, b[index]!));
}

function sameRest(a: JsonNode, b: JsonNode): boolean {
  return sameNumbers(a.matrix ?? [], b.matrix ?? [])
    && sameNumbers(a.translation ?? [0, 0, 0], b.translation ?? [0, 0, 0])
    && sameNumbers(a.rotation ?? [0, 0, 0, 1], b.rotation ?? [0, 0, 0, 1])
    && sameNumbers(a.scale ?? [1, 1, 1], b.scale ?? [1, 1, 1]);
}

function skinJointNames(document: SkinDocument, skin: JsonSkin): string[] {
  const joints = skin.joints;
  if (!Array.isArray(joints) || !joints.length || joints.length > 64) throw new Error("Skin has no supported joint list");
  const names = joints.map((index) => document.nodes?.[index]?.name);
  // Any non-empty name, as the engine's catalog accepts.
  if (names.some((name) => typeof name !== "string" || !name) || new Set(names).size !== names.length) {
    throw new Error("Skin joints must have unique names");
  }
  return names as string[];
}

function skinnedMeshes(gltf: GLTF, skinIndex: number): SkinnedMesh[] {
  const document = gltf.parser.json as SkinDocument;
  const associations = gltf.parser.associations as Map<Object3D, Association>;
  const result: SkinnedMesh[] = [];
  gltf.scene.traverse((object) => {
    if (!(object instanceof SkinnedMesh)) return;
    // The mesh's node is its nearest object the loader tagged with a node index: the mesh itself, or, when the
    // mesh has several primitives or its node is a joint, the Group or Bone the loader wraps it in.
    let owner: Object3D | null = object;
    let nodeIndex = associations.get(owner)?.nodes;
    while (nodeIndex === undefined && (owner = owner.parent)) nodeIndex = associations.get(owner)?.nodes;
    if (nodeIndex !== undefined && document.nodes?.[nodeIndex]?.skin === skinIndex) result.push(object);
  });
  return result;
}

/** A loaded object's glTF node name as the file writes it; the loader renames nodes ("Head Anchor" loads as "Head_Anchor"). */
function fileNodeName(gltf: GLTF, object: Object3D): string | undefined {
  const index = (gltf.parser.associations as Map<Object3D, Association>).get(object)?.nodes;
  return index === undefined ? undefined : (gltf.parser.json as SkinDocument).nodes?.[index]?.name;
}

/** The object a glTF node became, found by the node's name in the file. */
export function nodeByFileName(gltf: GLTF, name: string): Object3D | undefined {
  let found: Object3D | undefined;
  gltf.scene.traverse((object) => {
    if (!found && fileNodeName(gltf, object) === name) found = object;
  });
  return found;
}

function skeletonByName(gltf: GLTF, mesh: SkinnedMesh, names: readonly string[]): Map<string, { index: number; inverse: number[] }> {
  const bones = mesh.skeleton.bones;
  if (bones.length !== names.length || mesh.skeleton.boneInverses.length !== names.length) {
    throw new Error("Loaded skeleton does not match its skin joint list");
  }
  const byName = new Map<string, { index: number; inverse: number[] }>();
  bones.forEach((bone, index) => {
    const name = fileNodeName(gltf, bone);
    if (name === undefined || name !== names[index] || byName.has(name)) throw new Error("Loaded skeleton joint order or names do not match the skin");
    byName.set(name, { index, inverse: mesh.skeleton.boneInverses[index]!.toArray() });
  });
  return byName;
}

function skinIndexAttribute(mesh: SkinnedMesh): BufferAttribute {
  const attribute = mesh.geometry.getAttribute("skinIndex");
  if (!attribute || attribute.itemSize !== 4 || !("getComponent" in attribute) || !("setComponent" in attribute)) {
    throw new Error("Skinned clothing requires a four-component skinIndex attribute");
  }
  return attribute as BufferAttribute;
}

/** Dispose each skeleton owned by a scene tree once, including shared clothing skeletons. */
/**
 * A mesh with skin weights that a node without a skin also uses loads as a SkinnedMesh with no skeleton, which
 * three.js can neither draw nor dispose. Swap each for a plain mesh drawing the same shape at rest.
 */
export function plainUnboundSkins(gltf: GLTF): void {
  const associations = gltf.parser?.associations as Map<Object3D, Association> | undefined;
  const unbound: SkinnedMesh[] = [];
  gltf.scene.traverse((object) => {
    if (object instanceof SkinnedMesh && !object.skeleton) unbound.push(object);
  });
  for (const mesh of unbound) {
    const plain = new Mesh(mesh.geometry, mesh.material).copy(mesh, false);
    for (const child of [...mesh.children]) plain.add(child);
    mesh.parent?.add(plain);
    mesh.removeFromParent();
    const association = associations?.get(mesh);
    if (association) associations!.set(plain, association);
  }
}

export function disposeSkinnedSkeletons(root: Object3D): void {
  const skeletons = new Set<Skeleton>();
  root.traverse((object) => {
    if (object instanceof SkinnedMesh) skeletons.add(object.skeleton);
  });
  for (const skeleton of skeletons) skeleton.dispose();
}

/** Validate a wearable skin against the selected character skin, then bind it to that instance's live bones. */
export function bindSkinnedAttachment(character: GLTF, clothing: GLTF, skinName: string): void {
  if (clothing.animations.length) throw new Error("Skinned wearable GLB cannot declare animation");
  if (!skinName) throw new Error("Selected character skin must have a name");
  const characterDocument = character.parser.json as SkinDocument;
  const clothingDocument = clothing.parser.json as SkinDocument;
  const matchingSkins = (characterDocument.skins ?? []).flatMap((skin, index) => skin.name === skinName ? [index] : []);
  const characterSkinIndex = matchingSkins.length === 1 ? matchingSkins[0]! : -1;
  if (characterSkinIndex < 0) throw new Error("Selected character skin is missing");
  const clothingSkins = clothingDocument.skins ?? [];
  if (clothingSkins.length !== 1) throw new Error("Skinned wearable must declare exactly one skin");
  const characterSkin = characterDocument.skins![characterSkinIndex]!;
  const clothingSkin = clothingSkins[0]!;
  const characterNames = skinJointNames(characterDocument, characterSkin);
  const clothingNames = skinJointNames(clothingDocument, clothingSkin);
  if (characterNames.length !== clothingNames.length || characterNames.some((name) => !clothingNames.includes(name))) {
    throw new Error("Wearable joint names do not match the selected character skin");
  }

  const characterJointNodes = new Map(characterNames.map((name, index) => [name, characterDocument.nodes![characterSkin.joints![index]!]!]));
  const clothingJointNodes = new Map(clothingNames.map((name, index) => [name, clothingDocument.nodes![clothingSkin.joints![index]!]!]));
  for (const name of characterNames) {
    if (!sameRest(characterJointNodes.get(name)!, clothingJointNodes.get(name)!)) {
      throw new Error(`Wearable rest transform differs for joint ${name}`);
    }
  }

  const characterMeshes = skinnedMeshes(character, characterSkinIndex);
  const clothingMeshes = skinnedMeshes(clothing, 0);
  if (!characterMeshes.length || !clothingMeshes.length) throw new Error("Skin must be used by a skinned mesh");
  const targetSkeleton = characterMeshes[0]!.skeleton;
  const targetByName = skeletonByName(character, characterMeshes[0]!, characterNames);
  for (const mesh of characterMeshes.slice(1)) {
    if (mesh.skeleton !== targetSkeleton) throw new Error("Character skin uses multiple skeleton instances");
    skeletonByName(character, mesh, characterNames);
  }

  const remaps = new Map<string, number>();
  for (const name of characterNames) {
    const target = targetByName.get(name)!;
    const clothingMesh = clothingMeshes[0]!;
    const source = skeletonByName(clothing, clothingMesh, clothingNames).get(name)!;
    // The engine's compatible_skin contract uses each named joint's inverse bind matrix
    // to establish the shared skin coordinate space. Validate it before rebinding.
    if (!sameNumbers(source.inverse, target.inverse)) throw new Error(`Wearable inverse bind matrix differs for joint ${name}`);
    remaps.set(String(source.index), target.index);
  }
  for (const mesh of clothingMeshes.slice(1)) {
    const source = skeletonByName(clothing, mesh, clothingNames);
    for (const name of characterNames) {
      if (!sameNumbers(source.get(name)!.inverse, targetByName.get(name)!.inverse)) {
        throw new Error(`Wearable inverse bind matrix differs for joint ${name}`);
      }
    }
  }

  const geometryRemaps = new Map<object, BufferAttribute>();
  for (const mesh of clothingMeshes) {
    const original = skinIndexAttribute(mesh);
    let mapped = geometryRemaps.get(mesh.geometry);
    if (!mapped) {
      const clone = original.clone() as BufferAttribute;
      for (let vertex = 0; vertex < clone.count; vertex += 1) {
        for (let component = 0; component < 4; component += 1) {
          const sourceIndex = clone.getComponent(vertex, component);
          const targetIndex = remaps.get(String(sourceIndex));
          if (targetIndex === undefined) throw new Error("Wearable vertex references an unknown joint");
          clone.setComponent(vertex, component, targetIndex);
        }
      }
      mapped = clone;
      geometryRemaps.set(mesh.geometry, mapped);
    }
  }

  // The wearable's own geometry and skeleton are replaced below; nothing else holds them, so free them here.
  const replaced = new Set<{ dispose(): void }>();
  for (const mesh of clothingMeshes) {
    const mapped = geometryRemaps.get(mesh.geometry)!;
    replaced.add(mesh.geometry).add(mesh.skeleton);
    mesh.geometry = mesh.geometry.clone();
    mesh.geometry.setAttribute("skinIndex", mapped);
    mesh.bind(targetSkeleton, mesh.bindMatrix.clone());
  }
  replaced.forEach((resource) => resource.dispose());
}
