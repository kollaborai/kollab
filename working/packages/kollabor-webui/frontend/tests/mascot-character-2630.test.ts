import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";
import {
  AnimationClip,
  AnimationMixer,
  Bone,
  BufferAttribute,
  BufferGeometry,
  Float32BufferAttribute,
  Matrix4,
  MeshBasicMaterial,
  Scene,
  Skeleton,
  SkinnedMesh,
  Texture,
  Vector3,
  VectorKeyframeTrack,
} from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { resolveActivity } from "../src/components/mascots/activity";
import { activitySequence, frameAt, resolveAnchors } from "../src/components/mascots/frames2d";
import { MASCOT_ACTIVITIES } from "../src/components/mascots/types";
import { frameContainsAnimatedModel, inspectGLB } from "../src/components/mascots/three-host";
import { isCompatiblePart, isValidCoatVisual } from "../src/components/mascots/compatibility";
import { bindSkinnedAttachment, disposeSkinnedSkeletons } from "../src/components/mascots/skinned-attachment";
import type { CoatVisual, Frames2DActivity, MascotCharacterManifest, MascotPartManifest } from "../src/components/mascots/types";

const examples = join(process.cwd(), "../../../bundles/mascots/examples");
// Node cannot decode the GLB's embedded PNG textures; the browser host loads them for real.
const nodeLoader = () => new GLTFLoader().register(() => ({ name: "node-no-images", loadTexture: async () => new Texture() }));
const smallSequence: Frames2DActivity = {
  loop: false,
  frames: [
    { durationMs: 100, shapes: [] },
    { durationMs: 200, shapes: [], anchors: { crown: [0.5, 0.25, 0.2, 1] } },
  ],
};

function syntheticSkin(jointNames: string[], options: { restJoint?: string; inverseJoint?: string } = {}) {
  const scene = new Scene();
  const bones = new Map<string, Bone>();
  for (const name of jointNames) {
    const bone = new Bone();
    bone.name = name;
    bones.set(name, bone);
    scene.add(bone);
  }
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute([1, 0, 0], 3));
  geometry.setAttribute("skinIndex", new BufferAttribute(new Uint16Array([0, 0, 0, 0]), 4));
  geometry.setAttribute("skinWeight", new Float32BufferAttribute([1, 0, 0, 0], 4));
  const mesh = new SkinnedMesh(geometry, new MeshBasicMaterial());
  const inverses = jointNames.map((name) => name === options.inverseJoint
    ? new Matrix4().makeTranslation(0, 1, 0)
    : new Matrix4());
  mesh.bind(new Skeleton(jointNames.map((name) => bones.get(name)!), inverses), new Matrix4());
  scene.add(mesh);
  const nodeByName = new Map(jointNames.map((name, index) => [name, index]));
  const nodes = jointNames.map((name) => ({
    name,
    translation: name === options.restJoint ? [0, 0.25, 0] : [0, 0, 0],
    rotation: [0, 0, 0, 1],
    scale: [1, 1, 1],
  }));
  const meshNode = nodes.length;
  nodes.push({ name: "ClothingMesh", skin: 0 } as (typeof nodes)[number]);
  const gltf = {
    scene,
    scenes: [scene],
    animations: [] as AnimationClip[],
    parser: {
      json: { nodes, skins: [{ name: "WalkerSkin", joints: jointNames.map((name) => nodeByName.get(name)!) }] },
      // As GLTFLoader leaves it: every node object, bones included, keeps its node index.
      associations: new Map<object, { nodes: number }>([[mesh, { nodes: meshNode }], ...jointNames.map((name, index): [object, { nodes: number }] => [bones.get(name)!, { nodes: index }])]),
    },
  };
  return { gltf: gltf as unknown as import("three/addons/loaders/GLTFLoader.js").GLTF, mesh, bones };
}

describe("mascot activity and frame host contract", () => {
  it("keeps the shared activity vocabulary and applies the documented fallback order", () => {
    const map = { idle: {}, working: {}, speaking: {} };
    expect(resolveActivity(map, "speaking")).toBe("speaking");
    expect(resolveActivity(map, "searching")).toBe("working");
    expect(resolveActivity(map, "dance")).toBe("idle");
    expect(resolveActivity({ idle: {} }, "offline")).toBeNull();
    expect(MASCOT_ACTIVITIES).toEqual(["idle", "thinking", "speaking", "typing", "reading", "searching", "messaging", "tasking", "error", "waiting", "dreaming", "dance", "booting", "offline"]);
  });

  it("advances 2D frames, loops explicitly, and holds the final non-looping pose", () => {
    expect(frameAt(smallSequence, 0).index).toBe(0);
    expect(frameAt(smallSequence, 101).index).toBe(1);
    expect(frameAt(smallSequence, 900).index).toBe(1);
    expect(frameAt({ ...smallSequence, loop: true }, 301).index).toBe(0);
  });

  it("holds authored anchors across omitted frames and resets them at activity entry", () => {
    const defaults = { crown: [0.5, 0.28, 0, 1] as const };
    const authored = { crown: [0.4, 0.2, -0.1, 0.9] as const };
    const first = resolveAnchors(defaults, { ...smallSequence.frames[1]!, anchors: authored }, {}, true);
    const held = resolveAnchors(defaults, { durationMs: 100, shapes: [] }, first, false);
    const reset = resolveAnchors(defaults, { durationMs: 100, shapes: [] }, first, true);
    expect(held.crown).toEqual(authored.crown);
    expect(reset.crown).toEqual(defaults.crown);
  });

  it("keeps the shipped 2D sample within sequence limits and animates its crown anchor", async () => {
    const sample = JSON.parse(await readFile(join(examples, "puddle/local.puddle.json"), "utf8"));
    expect(sample.visual.format).toBe("frames2d");
    for (const sequence of Object.values(sample.visual.activities) as Frames2DActivity[]) {
      expect(sequence.frames.length).toBeLessThanOrEqual(60);
      expect(sequence.frames.reduce((sum, frame) => sum + frame.durationMs, 0)).toBeLessThanOrEqual(30_000);
      expect(sequence.frames.every((frame) => frame.durationMs >= 33 && frame.durationMs <= 2_000)).toBe(true);
    }
    const idle = activitySequence(sample.visual.activities, "idle")!;
    expect(frameAt(idle, 0).frame.anchors?.crown).not.toEqual(frameAt(idle, 701).frame.anchors?.crown);
  });
});

describe("shipped clay walker GLB", () => {
  it("fits its animated travel in the declared frame and carries its headwear anchor", async () => {
    const model = await readFile(join(examples, "clay-walker/body.glb"));
    const headwearModel = await readFile(join(examples, "clay-walker/headwear.glb"));
    const manifest = JSON.parse(await readFile(join(examples, "clay-walker/local.clay-walker.json"), "utf8"));
    const attachment = JSON.parse(await readFile(join(examples, "clay-walker/local.clay-walker-headwear.json"), "utf8"));
    const gemHat = JSON.parse(await readFile(join(examples, "hamburger-hat/local.hamburger-hat.json"), "utf8"));
    expect(attachment.visual).toEqual({ format: "mesh3d", model: "headwear.glb" });
    expect(manifest.slots.headwear).toMatchObject({ format: "mesh3d", anchor: "Headwear" });
    expect(attachment.profile).toBe(manifest.slots.headwear.profile);
    expect(isCompatiblePart(manifest, "headwear", attachment)).toBe(true);
    expect(isCompatiblePart(manifest, "headwear", gemHat)).toBe(false);
    inspectGLB(model.buffer.slice(model.byteOffset, model.byteOffset + model.byteLength));
    inspectGLB(headwearModel.buffer.slice(headwearModel.byteOffset, headwearModel.byteOffset + headwearModel.byteLength));
    expect(() => inspectGLB(new ArrayBuffer(8 * 1024 * 1024 + 1))).toThrow(/size/);
    const view = new DataView(model.buffer, model.byteOffset, model.byteLength);
    const jsonSize = view.getUint32(12, true);
    const json = JSON.parse(new TextDecoder().decode(model.subarray(20, 20 + jsonSize)).trim());
    json.buffers[0].uri = "https://invalid.example/character.bin";
    const jsonBytes = new TextEncoder().encode(JSON.stringify(json));
    const paddedJsonBytes = (jsonBytes.length + 3) & ~3;
    const binHeaderAt = 20 + jsonSize;
    const binLength = view.getUint32(binHeaderAt, true);
    const total = 12 + 8 + paddedJsonBytes + 8 + binLength;
    const hostile = new ArrayBuffer(total);
    const hostileView = new DataView(hostile);
    hostileView.setUint32(0, 0x46546c67, true);
    hostileView.setUint32(4, 2, true);
    hostileView.setUint32(8, total, true);
    hostileView.setUint32(12, paddedJsonBytes, true);
    hostileView.setUint32(16, 0x4e4f534a, true);
    new Uint8Array(hostile, 20, jsonBytes.length).set(jsonBytes);
    new Uint8Array(hostile, 20 + jsonBytes.length, paddedJsonBytes - jsonBytes.length).fill(0x20);
    hostileView.setUint32(20 + paddedJsonBytes, binLength, true);
    hostileView.setUint32(24 + paddedJsonBytes, 0x004e4942, true);
    new Uint8Array(hostile, 28 + paddedJsonBytes).set(model.subarray(binHeaderAt + 8, binHeaderAt + 8 + binLength));
    expect(() => inspectGLB(hostile)).toThrow(/embedded binary buffer/);
    const gltf = await new Promise<any>((resolve, reject) => {
      nodeLoader().parse(model.buffer.slice(model.byteOffset, model.byteOffset + model.byteLength), "", resolve, reject);
    });
    expect(gltf.animations.map((clip: { name: string }) => clip.name)).toEqual(["Stroll", "Think", "Talk", "Work", "Startled", "Rest"]);
    expect(frameContainsAnimatedModel(gltf, manifest.visual.frame)).toBe(true);
    const anchor = gltf.scene.getObjectByName(manifest.slots.headwear.anchor);
    expect(anchor).toBeTruthy();
    const accessory = await new Promise<any>((resolve, reject) => {
      nodeLoader().parse(headwearModel.buffer.slice(headwearModel.byteOffset, headwearModel.byteOffset + headwearModel.byteLength), "", resolve, reject);
    });
    anchor!.add(accessory.scene);
    const mixer = new AnimationMixer(gltf.scene);
    mixer.clipAction(gltf.animations[0]!).play();
    mixer.setTime(0);
    gltf.scene.updateMatrixWorld(true);
    const start = accessory.scene.getWorldPosition(new Vector3()).x;
    mixer.setTime(0.5);
    gltf.scene.updateMatrixWorld(true);
    const moved = accessory.scene.getWorldPosition(new Vector3()).x;
    expect(moved).not.toBe(start);
    mixer.stopAllAction();
  });

  it("uses the selected character slot for coat presets and skin names", () => {
    const coatCharacter = {
      schemaVersion: 1,
      kind: "character",
      id: "local.coat-test",
      label: "Coat test",
      poster: "poster.png",
      visual: { format: "frames2d", defaultAnchors: {}, activities: { idle: { loop: true, frames: [] } } },
      slots: { hair: { profile: "gem.hair.v1", format: "coat" } },
    } as MascotCharacterManifest;
    const coatPart = {
      schemaVersion: 1,
      kind: "part",
      id: "local.shaggy-hair",
      label: "Shaggy hair",
      slot: "hair",
      profile: "gem.hair.v1",
      visual: { format: "coat", preset: "shaggy", color: "gem", knobs: { length: 0.8, gloss: 1 } },
    } as MascotPartManifest;
    expect(isValidCoatVisual(coatPart.visual as CoatVisual)).toBe(true);
    expect(isCompatiblePart(coatCharacter, "hair", coatPart)).toBe(true);
    expect(isValidCoatVisual({ format: "coat", preset: "shaggy", knobs: { length: 0.81 } })).toBe(false);
    expect(isValidCoatVisual({ format: "coat", preset: "shaggy", color: [256, 0, 0] })).toBe(false);

    const skinnedCharacter = {
      ...coatCharacter,
      slots: { clothing: { profile: "clay.body.v1", format: "skinnedMesh3d", skin: "WalkerSkin" } },
    } as MascotCharacterManifest;
    const clothing = {
      ...coatPart,
      id: "local.clay-clothing",
      slot: "clothing",
      profile: "clay.body.v1",
      visual: { format: "skinnedMesh3d", model: "clothing.glb" },
    } as MascotPartManifest;
    expect(isCompatiblePart(skinnedCharacter, "clothing", clothing)).toBe(true);
    expect("skin" in clothing.visual).toBe(false);
    expect(skinnedCharacter.slots?.clothing).toMatchObject({ skin: "WalkerSkin" });
  });
});

describe("skinned clothing attachment runtime", () => {
  it("remaps reordered joints to the character instance and follows its animated pose", () => {
    const character = syntheticSkin(["Root", "Joint"]);
    const clothing = syntheticSkin(["Joint", "Root"]);
    const originalGeometry = clothing.mesh.geometry;
    expect(clothing.mesh.geometry.getAttribute("skinIndex").getComponent(0, 0)).toBe(0);

    bindSkinnedAttachment(character.gltf, clothing.gltf, "WalkerSkin");

    expect(clothing.mesh.skeleton).toBe(character.mesh.skeleton);
    expect(clothing.mesh.geometry).not.toBe(originalGeometry);
    expect(clothing.mesh.geometry.getAttribute("skinIndex").getComponent(0, 0)).toBe(1);
    const mixer = new AnimationMixer(character.gltf.scene);
    const clip = new AnimationClip("MoveJoint", 1, [new VectorKeyframeTrack("Joint.position", [0, 1], [0, 0, 0, 0, 1, 0])]);
    mixer.clipAction(clip).play();
    mixer.setTime(0.5);
    character.gltf.scene.updateMatrixWorld(true);
    character.mesh.skeleton.update();
    const posed = clothing.mesh.applyBoneTransform(0, new Vector3(1, 0, 0));
    expect(posed.y).toBeCloseTo(0.5);
    mixer.stopAllAction();

    const skeletonDispose = vi.spyOn(character.mesh.skeleton, "dispose");
    character.gltf.scene.add(clothing.gltf.scene);
    disposeSkinnedSkeletons(character.gltf.scene);
    expect(skeletonDispose).toHaveBeenCalledTimes(1);
  });

  it("keeps two clothing instances bound to their own character skeletons", () => {
    const firstCharacter = syntheticSkin(["Root", "Joint"]);
    const secondCharacter = syntheticSkin(["Root", "Joint"]);
    const firstClothing = syntheticSkin(["Joint", "Root"]);
    const secondClothing = syntheticSkin(["Joint", "Root"]);

    bindSkinnedAttachment(firstCharacter.gltf, firstClothing.gltf, "WalkerSkin");
    bindSkinnedAttachment(secondCharacter.gltf, secondClothing.gltf, "WalkerSkin");

    expect(firstClothing.mesh.skeleton).toBe(firstCharacter.mesh.skeleton);
    expect(secondClothing.mesh.skeleton).toBe(secondCharacter.mesh.skeleton);
    expect(firstClothing.mesh.skeleton).not.toBe(secondClothing.mesh.skeleton);

    const mixer = new AnimationMixer(firstCharacter.gltf.scene);
    mixer.clipAction(new AnimationClip("MoveFirst", 1, [
      new VectorKeyframeTrack("Joint.position", [0, 1], [0, 0, 0, 0, 1, 0]),
    ])).play();
    mixer.setTime(0.5);
    firstCharacter.gltf.scene.updateMatrixWorld(true);
    secondCharacter.gltf.scene.updateMatrixWorld(true);
    firstCharacter.mesh.skeleton.update();
    secondCharacter.mesh.skeleton.update();
    expect(firstClothing.mesh.applyBoneTransform(0, new Vector3(1, 0, 0)).y).toBeCloseTo(0.5);
    expect(secondClothing.mesh.applyBoneTransform(0, new Vector3(1, 0, 0)).y).toBeCloseTo(0);
    mixer.stopAllAction();
  });

  it.each([
    ["joint set", ["Joint", "Other"], {}, /joint names/],
    ["rest transform", ["Joint", "Root"], { restJoint: "Joint" }, /rest transform/],
    ["inverse bind matrix", ["Joint", "Root"], { inverseJoint: "Joint" }, /inverse bind matrix/],
  ])("rejects mismatched %s before changing the clothing geometry", (_label, names, options, message) => {
    const character = syntheticSkin(["Root", "Joint"]);
    const clothing = syntheticSkin(names as string[], options as { restJoint?: string; inverseJoint?: string });
    const originalGeometry = clothing.mesh.geometry;
    expect(() => bindSkinnedAttachment(character.gltf, clothing.gltf, "WalkerSkin")).toThrow(message);
    expect(clothing.mesh.geometry).toBe(originalGeometry);
    expect(clothing.mesh.skeleton).not.toBe(character.mesh.skeleton);
  });

  it("rejects an animated clothing rig before rebinding it", () => {
    const character = syntheticSkin(["Root", "Joint"]);
    const clothing = syntheticSkin(["Root", "Joint"]);
    clothing.gltf.animations = [new AnimationClip("ClothingMotion", 1, [])];
    const sourceSkeleton = clothing.mesh.skeleton;
    expect(() => bindSkinnedAttachment(character.gltf, clothing.gltf, "WalkerSkin")).toThrow(/cannot declare animation/);
    expect(clothing.mesh.skeleton).toBe(sourceSkeleton);
  });
});
