import * as THREE from "three";
import { GLTFExporter } from "three/addons/exporters/GLTFExporter.js";
import { mkdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const exporter = new GLTFExporter();
globalThis.FileReader ??= class {
  result = null;
  onloadend = null;
  readAsArrayBuffer(blob) {
    blob.arrayBuffer().then((buffer) => {
      this.result = buffer;
      this.onloadend?.();
    });
  }
};
const clay = new THREE.MeshStandardMaterial({ color: 0xc96f48, roughness: 0.82 });
const shadow = new THREE.MeshStandardMaterial({ color: 0x773d32, roughness: 0.9 });
const cream = new THREE.MeshStandardMaterial({ color: 0xffe4c5, roughness: 0.72 });
const ink = new THREE.MeshStandardMaterial({ color: 0x332d35, roughness: 0.64 });
const mustard = new THREE.MeshStandardMaterial({ color: 0xe8ad43, roughness: 0.75 });

function sphere(name, material, position, scale) {
  const mesh = new THREE.Mesh(new THREE.SphereGeometry(1, 20, 14), material);
  mesh.name = name;
  mesh.position.set(...position);
  mesh.scale.set(...scale);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  return mesh;
}

function makeClayWalker() {
  const root = new THREE.Group();
  root.name = "ClayWalker";
  const torso = new THREE.Group();
  torso.name = "Body";
  root.add(torso);
  torso.add(sphere("ClayBody", clay, [0, 0.78, 0], [0.48, 0.64, 0.34]));
  torso.add(sphere("ClayHead", clay, [0, 1.48, 0], [0.48, 0.47, 0.4]));
  torso.add(sphere("LeftEye", ink, [-0.17, 1.52, 0.365], [0.055, 0.078, 0.04]));
  torso.add(sphere("RightEye", ink, [0.17, 1.52, 0.365], [0.055, 0.078, 0.04]));
  const mouth = sphere("Smile", shadow, [0, 1.31, 0.373], [0.14, 0.035, 0.025]);
  torso.add(mouth);
  const leftBrow = sphere("LeftBrow", clay, [-0.17, 1.66, 0.37], [0.09, 0.025, 0.025]);
  const rightBrow = sphere("RightBrow", clay, [0.17, 1.66, 0.37], [0.09, 0.025, 0.025]);
  torso.add(leftBrow, rightBrow);
  const legs = [];
  for (const [name, x] of [["LeftLeg", -0.19], ["RightLeg", 0.19]]) {
    const leg = new THREE.Group();
    leg.name = name;
    leg.position.set(x, 0.36, 0);
    leg.add(sphere(`${name}Foot`, shadow, [0, -0.18, 0.04], [0.14, 0.21, 0.17]));
    root.add(leg);
    legs.push(leg);
  }
  for (const [name, x] of [["LeftArm", -0.46], ["RightArm", 0.46]]) {
    const arm = sphere(name, clay, [x, 0.88, 0], [0.13, 0.34, 0.14]);
    arm.rotation.z = x < 0 ? -0.22 : 0.22;
    root.add(arm);
  }
  const headwear = new THREE.Group();
  headwear.name = "Headwear";
  headwear.position.set(0, 1.91, 0);
  root.add(headwear);
  root.userData.parts = { torso, legs, mouth, leftBrow, rightBrow };
  return root;
}

function makeClip(name, expression) {
  const times = [0, 0.5, 1, 1.5, 2];
  const root = new THREE.VectorKeyframeTrack("ClayWalker.position", times, [-0.36, 0, 0, 0, 0, 0, 0.36, 0, 0, 0, 0, 0, -0.36, 0, 0], THREE.InterpolateSmooth);
  const headBob = new THREE.VectorKeyframeTrack("Body.position", times, [0, 0, 0, 0, 0.045, 0, 0, 0, 0, 0, 0.045, 0, 0, 0, 0]);
  const quaternionTrack = (name, angles) => new THREE.QuaternionKeyframeTrack(
    `${name}.quaternion`, times,
    angles.flatMap((angle) => [0, 0, Math.sin(angle / 2), Math.cos(angle / 2)]),
  );
  const leftLeg = quaternionTrack("LeftLeg", [-0.32, 0, 0.32, 0, -0.32]);
  const rightLeg = quaternionTrack("RightLeg", [0.32, 0, -0.32, 0, 0.32]);
  const eyes = new THREE.VectorKeyframeTrack("LeftEye.scale", times, [0.055, 0.078, 0.04, 0.055, 0.078, 0.04, 0.055, 0.078, 0.04, 0.055, 0.078, 0.04, 0.055, 0.078, 0.04]);
  const eyeRight = new THREE.VectorKeyframeTrack("RightEye.scale", times, [0.055, 0.078, 0.04, 0.055, 0.078, 0.04, 0.055, 0.078, 0.04, 0.055, 0.078, 0.04, 0.055, 0.078, 0.04]);
  const mouth = new THREE.VectorKeyframeTrack("Smile.scale", times, expression.mouth);
  const brow = new THREE.VectorKeyframeTrack("LeftBrow.position", times, expression.brow.flatMap((y) => [-0.17, y, 0.37]));
  const rightBrow = new THREE.VectorKeyframeTrack("RightBrow.position", times, expression.brow.flatMap((y) => [0.17, y, 0.37]));
  const tracks = [root, headBob, leftLeg, rightLeg, eyes, eyeRight, mouth, brow, rightBrow];
  return new THREE.AnimationClip(name, 2, tracks);
}

async function exportBinary(scene, animations, filename) {
  const bytes = await exporter.parseAsync(scene, { binary: true, onlyVisible: true, trs: false, animations });
  await writeFile(join(here, filename), Buffer.from(bytes));
}

async function writePoster() {
  const { spawnSync } = await import("node:child_process");
  const result = spawnSync("python3", [join(here, "draw-poster.py"), join(here, "poster.png")], { stdio: "inherit" });
  if (result.status !== 0) throw new Error("poster generator failed");
}

await mkdir(here, { recursive: true });
const walker = makeClayWalker();
const { parts } = walker.userData;
delete walker.userData.parts;
const stroll = makeClip("Stroll", { mouth: [0.14, 0.035, 0.025, 0.17, 0.035, 0.025, 0.14, 0.035, 0.025, 0.17, 0.035, 0.025, 0.14, 0.035, 0.025], brow: [1.66, 1.68, 1.66, 1.68, 1.66] });
const think = makeClip("Think", { mouth: [0.04, 0.05, 0.025, 0.04, 0.05, 0.025, 0.04, 0.05, 0.025, 0.04, 0.05, 0.025, 0.04, 0.05, 0.025], brow: [1.68, 1.72, 1.68, 1.72, 1.68], blink: true });
const talk = makeClip("Talk", { mouth: [0.13, 0.035, 0.025, 0.13, 0.11, 0.025, 0.13, 0.035, 0.025, 0.13, 0.11, 0.025, 0.13, 0.035, 0.025], brow: [1.66, 1.69, 1.66, 1.69, 1.66] });
const work = makeClip("Work", { mouth: [0.09, 0.035, 0.025, 0.09, 0.06, 0.025, 0.09, 0.035, 0.025, 0.09, 0.06, 0.025, 0.09, 0.035, 0.025], brow: [1.70, 1.72, 1.70, 1.72, 1.70] });
const startled = makeClip("Startled", { mouth: [0.09, 0.1, 0.025, 0.09, 0.1, 0.025, 0.09, 0.1, 0.025, 0.09, 0.1, 0.025, 0.09, 0.1, 0.025], brow: [1.77, 1.79, 1.77, 1.79, 1.77] });
const rest = makeClip("Rest", { mouth: [0.08, 0.02, 0.025, 0.08, 0.02, 0.025, 0.08, 0.02, 0.025, 0.08, 0.02, 0.025, 0.08, 0.02, 0.025], brow: [1.63, 1.61, 1.63, 1.61, 1.63], blink: true });
await exportBinary(walker, [stroll, think, talk, work, startled, rest], "body.glb");

const hat = new THREE.Group();
hat.name = "ClayWalkerHat";
hat.add(sphere("HatCap", mustard, [0, 0.08, 0], [0.37, 0.16, 0.33]));
hat.add(sphere("HatBrim", shadow, [0, 0, 0.03], [0.42, 0.055, 0.37]));
await exportBinary(hat, [], "headwear.glb");
await writePoster();

console.log("Wrote body.glb, headwear.glb, and poster.png");
