// Clay Walker: a stop-motion style villager in a striped jumper, sculpted in code.
// `npm run build` writes body.glb, headwear.glb and poster.png next to this file.
import * as THREE from "three";
import { GLTFExporter } from "three/addons/exporters/GLTFExporter.js";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import { spawnSync } from "node:child_process";
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, join as path } from "node:path";
import {
  addShape, any, ball, blendPigment, both, carve, clamp, clayBumps, clayTint, ease, egg, join, knit, knitBumps, knitYarn,
  limb, lumpy, mix, noise, overlap, pigment, place, roll, sculpt,
} from "./clay.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const { abs, cos, exp, hypot, max, min, sin, PI } = Math;

// --- Materials. Four textures in all: clay grain and tint, yarn and its stitches ---

const BLUE = "#5592d0", YELLOW = "#e9c139", GREEN = "#4d9b76";
const STRIPES = [BLUE, BLUE, YELLOW, YELLOW, GREEN, BLUE, YELLOW, YELLOW, BLUE, BLUE, YELLOW, YELLOW, GREEN, BLUE, BLUE, BLUE];
const glTFBumps = new THREE.Vector2(1, -1); // tells GLTFExporter the bump map is already in glTF's convention
const grain = clayBumps(), tint = clayTint();
const clay = new THREE.MeshStandardMaterial({ name: "Clay", vertexColors: true, roughness: 0.62, map: tint, normalMap: grain, normalScale: glTFBumps.clone().multiplyScalar(1.4) });
const worked = new THREE.MeshStandardMaterial({ name: "WorkedClay", vertexColors: true, roughness: 0.7, normalMap: grain, normalScale: glTFBumps.clone().multiplyScalar(2.4) });
const smooth = new THREE.MeshStandardMaterial({ name: "SmoothClay", vertexColors: true, color: new THREE.Color().setScalar(0.92), roughness: 0.6, normalMap: grain, normalScale: glTFBumps.clone().multiplyScalar(0.6) });
// Skin skips the tint map: its dust specks read as dirt on a face. The colour factor stands in for the map's average tone.
const skinClay = new THREE.MeshStandardMaterial({ name: "SkinClay", vertexColors: true, color: new THREE.Color().setScalar(0.92), roughness: 0.62, normalMap: grain, normalScale: glTFBumps.clone().multiplyScalar(1.4) });
const glaze = new THREE.MeshStandardMaterial({ name: "Glaze", vertexColors: true, roughness: 0.3 });
const wool = new THREE.MeshStandardMaterial({ name: "Wool", vertexColors: true, roughness: 0.95, map: knitYarn(STRIPES), normalMap: knitBumps(), normalScale: glTFBumps });

const solid = (hex) => { const c = pigment(hex); return () => c; };
/** Two pigments kneaded together unevenly. */
const marbled = (a, b, size = 0.12, bias = 0.4) => {
  const [p, q] = [pigment(a), pigment(b)];
  return (x, y, z) => blendPigment(p, q, clamp(bias + 0.5 * noise(x / size, y / size, z / size) + 0.2 * noise(x / size * 3.1, y / size * 3.1, z / size * 3.1)));
};
/** Where the front of a shape is, seen from the camera. */
const front = (field, x, y) => {
  let z = 1;
  for (let i = 0; i < 60; i++) z -= field(x, y, z) * 0.8;
  return z;
};

// --- Head, sculpted around the middle of the skull, then scaled and lifted onto the collar ---

const HEAD = { y: 1.9, z: 0.035, size: 1.34 }; // a big head on a small body reads as young and cute
const onHead = ([x, y, z]) => [x * HEAD.size, y * HEAD.size + HEAD.y, z * HEAD.size + HEAD.z];
const offHead = ([x, y, z]) => [x / HEAD.size, (y - HEAD.y) / HEAD.size, (z - HEAD.z) / HEAD.size];
const lift = (field) => place(field, [0, HEAD.y, HEAD.z], [0, 0, 0], HEAD.size);
const up = (g) => g.scale(HEAD.size, HEAD.size, HEAD.size).translate(0, HEAD.y, HEAD.z); // head space to the world

const skull = join(0.16, egg([0, 0.13, -0.03], [0.292, 0.285, 0.275]), egg([0, -0.07, 0], [0.345, 0.275, 0.31]), egg([0, -0.18, 0], [0.295, 0.19, 0.275]));
const cheeks = join(0.07, skull, both(egg([0.215, -0.1, 0.18], [0.12, 0.1, 0.115]))); // chubby, low on the face
const EYE = [0.152, 0.05, 0.18], EYE_SIZE = 0.118; // big eyes, set wide and low
const MOUTH = 0.095; // half the mouth's width
const lipTop = (x) => -0.142 + 0.03 * (x / MOUTH) ** 2;
const lipLow = (x) => -0.232 + 0.12 * abs(x / MOUTH) ** 2.2;
const smile = (x, y) => max((y - lipTop(x)) / 1.06, (lipLow(x) - y) / 1.3);
const ear = place(carve(0.025, egg([0, 0, 0], [0.068, 0.088, 0.045]), egg([0.004, 0.004, 0.04], [0.04, 0.058, 0.045])), [0.375, -0.005, -0.01], [0, 0.25, -0.12]);
const nose = egg([0, -0.055, 0.312], [0.064, 0.05, 0.056]); // a little button
const head = carve(0.028,
  join(0.03, cheeks, nose, both(ear), limb([0, -0.2, -0.04], [0, -0.28, -0.05], 0.16)),
  (x, y, z) => max(smile(x, y), 0.05 - z),
);
const SKIN = pigment("#eebd9d"), FLUSH = pigment("#ec8b7f");
const skin = (x, y, z) => {
  const near = (cx, cy, r) => exp(-((abs(x) - cx) ** 2 + (y - cy) ** 2) / (r * r));
  const blush = 1 - ease(0.03, 0.085, hypot(abs(x) - 0.235, (y + 0.1) * 1.15)); // round rosy cheeks
  const warm = blush * 0.72 + near(0, -0.055, 0.055) * 0.55 * ease(0.29, 0.35, z) + near(0.38, -0.01, 0.07) * 0.35;
  return blendPigment(SKIN, FLUSH, clamp(warm + 0.05 * noise(x * 9, y * 9, z * 9)));
};
const inMouth = (extra, depth) => (x, y, z) => max(smile(x, y) - extra, cheeks(x, y, z) + depth);
const tongue = overlap(0.02, egg([0.01, -0.215, 0.25], [0.07, 0.04, 0.08]), inMouth(0.01, 0.03));

/** Face shape "Shut": the jaw comes up until the lower lip meets the upper one, leaving a smile line. */
const shut = (tuck) => (x, y, z) => {
  const top = lipTop(x), gap = max(0, top - lipLow(x)), near = (1 - ease(MOUTH * 0.9, MOUTH * 1.7, abs(x))) * ease(-0.05, 0.12, z);
  const rise = y > top ? 0 : y > top - gap ? (top - y) * 0.96 : gap * 0.96 * (1 - ease(0, 0.16, top - gap - y));
  return [x, y + rise * near, z - tuck * near];
};
/** Face shape "Round": the corners pull in and drop, for an "ooh". */
const round = (x, y, z) => {
  const near = exp(-(((y + 0.175) / 0.12) ** 2)) * (1 - ease(MOUTH * 1.2, MOUTH * 2.4, abs(x))) * ease(-0.05, 0.15, z);
  return [x * (1 - 0.4 * near), y - (0.03 * (x / MOUTH) ** 2 + 0.045 * ease(-0.15, -0.24, y)) * near, z];
};
const inWorld = (warp) => (x, y, z) => onHead(warp(...offHead([x, y, z])));

// Hair: fat locks pressed onto a cap of clay.
const locks = [
  [[[-0.1, 0.35, 0.13], [-0.02, 0.42, 0.15], [0.07, 0.448, 0.13], [0.15, 0.44, 0.11], [0.225, 0.465, 0.09]], [0.036, 0.07, 0.07, 0.052, 0.032]],
  [[[0.05, 0.375, 0.13], [0.15, 0.36, 0.14], [0.245, 0.31, 0.11], [0.315, 0.312, 0.08], [0.333, 0.338, 0.06]], [0.03, 0.054, 0.053, 0.042, 0.027]],
  [[[0.215, 0.31, 0.1], [0.262, 0.215, 0.1], [0.285, 0.128, 0.09]], [0.038, 0.041, 0.026]],
  [[[0.25, 0.26, 0.03], [0.305, 0.235, 0.03], [0.352, 0.215, 0.04]], [0.042, 0.038, 0.027]],
  [[[-0.07, 0.365, 0.14], [-0.16, 0.378, 0.13], [-0.25, 0.366, 0.09], [-0.335, 0.385, 0.06]], [0.034, 0.058, 0.055, 0.032]],
  [[[-0.12, 0.41, 0.06], [-0.19, 0.438, 0.06], [-0.25, 0.462, 0.06]], [0.045, 0.038, 0.026]],
  [[[-0.1, 0.4, 0.12], [-0.1, 0.455, 0.11]], [0.032, 0.019]],
  [[[-0.18, 0.325, 0.14], [-0.275, 0.287, 0.1], [-0.36, 0.25, 0.06], [-0.415, 0.228, 0.05]], [0.036, 0.05, 0.045, 0.03]],
  [[[-0.262, 0.27, 0.09], [-0.298, 0.18, 0.09], [-0.312, 0.1, 0.08]], [0.04, 0.04, 0.026]],
  [[[-0.315, 0.22, 0.02], [-0.36, 0.165, 0.02], [-0.395, 0.118, 0.03]], [0.042, 0.036, 0.026]],
].map(([points, radii]) => roll(points.map(([x, y, z]) => [x, y + 0.02, z - 0.01]), radii.map((r) => 0.55 * r + 0.45 * max(...radii))));
const cap = overlap(0.05, (x, y, z) => skull(x, y, z) - 0.05, (x, y, z) => 0.16 - y + max(0, z) * 1.45 + min(0, z) * 0.5);
const gouged = (field) => (x, y, z) => field(x, y, z) + 0.005 * noise(x * 17, y * 17, z * 17) + 0.012 * max(0, noise(x * 38, y * 27, z * 38) - 0.36);
const hair = gouged(join(0.03, cap, ...locks)); // locks melt into one soft mop
const ginger = marbled("#f5862c", "#d9620f", 0.07, 0.4);
const BROW = [0.16, 0.232]; // where each brow sits on the forehead, and turns
const brow = (s) => roll([[0.232, 0.205], [0.19, 0.232], [0.14, 0.243], [0.095, 0.235]].map(([x, y]) => [s * x, y, front(cheeks, s * x, y) - 0.006]), [0.016, 0.022, 0.022, 0.016]);

// --- Body, standing in the world: feet at 0, facing the camera. Left and right are as the camera sees them ---

const torso = join(0.1, egg([0, 1.12, 0], [0.39, 0.42, 0.3]), egg([0, 1.29, 0], [0.4, 0.18, 0.25]));
const pot = join(0.08, egg([0, 0.98, 0], [0.412, 0.36, 0.322]), egg([0, 0.83, 0.02], [0.415, 0.24, 0.345]), egg([0, 0.74, 0], [0.36, 0.17, 0.3]));
const bibTop = (x) => 1.03 + 0.035 * (x / 0.24) ** 2;
/** The bib: a front panel with rounded top corners; beside it the dungarees stop at the waist. */
const bibCut = (() => {
  const r = 0.06, half = 0.285;
  const panel = (x, y) => { const dx = abs(x) - half + r, dy = y - bibTop(x) + r; return hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - r; };
  return join(0.04, panel, (x, y) => y - 0.9);
})();
const pocketShape = (x, y) => {
  const t = clamp((0.94 - y) / 0.18), w = mix(0.145, 0.1, t * t);
  return hypot(max(abs(x - 0.03) - w + 0.05, 0), max(abs(y - 0.852) - 0.088 + 0.05, 0)) - 0.05;
};
const onPot = (x, y, out) => [x, y, front(pot, x, y) + out];
const pocket = overlap(0.008, (x, y, z) => max(pot(x, y, z) - 0.032, -z), (x, y) => pocketShape(x, y));
const hem = overlap(0.006, (x, y, z) => max(pot(x, y, z) - 0.046, -z), (x, y) => max(pocketShape(x, y) - 0.004, 0.905 - y));
const crease = (points, depth = 0.012, r = 0.014) => roll(points.map(([x, y]) => onPot(x, y, depth)), [r * 0.3, r, r * 0.3]);
const dungarees = carve(0.02,
  join(0.008, overlap(0.03, lumpy(pot, 0.012, 0.16), bibCut), pocket, hem),
  crease([[0.012, 0.745], [0, 0.68], [-0.004, 0.6]], 0.004, 0.01),
  ...[[0.3, 0.86, 0.34, 0.78], [0.27, 0.8, 0.33, 0.72], [-0.3, 0.83, -0.35, 0.76], [-0.27, 0.92, -0.34, 0.88], [0.1, 0.66, 0.2, 0.64], [-0.12, 0.66, -0.22, 0.64]]
    .map(([a, b, c, d]) => crease([[a, b], [(a + c) / 2 + 0.012, (b + d) / 2], [c, d]])),
  roll([-0.22, -0.11, 0, 0.11, 0.22].map((x) => [x, bibTop(x) - 0.042, front(pot, x, bibTop(x) - 0.042) + 0.012]), [0.004, 0.008, 0.008, 0.008, 0.004]),
);
const strapLine = (x, y) => (abs(x) - mix(0.228, 0.372, (y - 1.0) / 0.42)) / hypot(1, 0.144 / 0.42);
const strap = overlap(0.014, (x, y, z) => torso(x, y, z) - 0.034, (x, y) => abs(strapLine(x, y)) - 0.046, (x, y, z) => max(0.955 - y, -0.12 - z));
const leather = marbled("#9c5a3b", "#7f4327", 0.15, 0.35);

const dip = (z) => 0.1 * ease(-0.05, 0.28, z); // the collar sags under the chin
const ruff = (x, y, z) => hypot(max(abs(hypot(x, z / 0.92) - 0.295) - 0.02, 0), max(abs(y - 1.425 + dip(z) * 0.5) - 0.07 + dip(z) * 0.3, 0)) - 0.03;
const COLLAR = [[1.3, 0.27], [1.345, 0.318], [1.41, 0.345], [1.48, 0.348], [1.54, 0.325], [1.563, 0.285], [1.54, 0.25], [1.47, 0.225]];
const collar = (u, v) => { // a fat rolled turtleneck
  const a = -PI / 2 - u * 2 * PI, rib = 0.008 * cos(u * 24 * 2 * PI) * ease(0, 0.15, v);
  const f = v * (COLLAR.length - 1), i = min(Math.floor(f), COLLAR.length - 2), t = f - i;
  const y = mix(COLLAR[i][0], COLLAR[i + 1][0], t), r = mix(COLLAR[i][1], COLLAR[i + 1][1], t);
  return [cos(a) * (r + rib), y - dip(sin(a) * r * 0.92) * ease(0.1, 0.7, v), sin(a) * (r * 0.92 + rib)];
};
const sweater = (u, v) => { // cast out from the middle of the chest onto the torso shape
  const a = -PI / 2 - u * 2 * PI, y = mix(0.84, 1.42, v), rise = ease(0.797, 1, v) * 0.8;
  const d = [cos(a), rise, sin(a)].map((c) => c / hypot(1, rise));
  let r = 0;
  for (let i = 0; i < 24; i++) r -= torso(d[0] * r, y + d[1] * r, d[2] * r);
  return [d[0] * r, y + d[1] * r, d[2] * r];
};

// Boots are sculpted at the origin, toes toward the camera, in four pieces so the colours meet cleanly.
const boot = (() => {
  const foot = (x, z, grow) => { const t = clamp((z + 0.05) / 0.22); return hypot(x, z - mix(-0.05, 0.17, t)) - mix(0.135, 0.168, t) - grow; };
  const sole = overlap(0.016, (x, y, z) => foot(x, z, 0.008), (x, y) => abs(y - 0.036) - 0.036);
  const toe = overlap(0.02, lumpy(egg([0, 0.112, 0.175], [0.16, 0.12, 0.152]), 0.006, 0.05), (x, y, z) => 0.105 - z + 0.15 * abs(x));
  const upper = join(0.05, limb([0, 0.16, -0.015], [0, 0.4, -0.02], 0.122, 0.132), egg([0, 0.11, -0.03], [0.128, 0.1, 0.12]), egg([0, 0.12, 0.09], [0.138, 0.12, 0.14]));
  const laces = any(...[0.205, 0.245, 0.285, 0.325].map((y, i) => roll([[-0.075, y - 0.006, 0.09 - i * 0.004], [0, y + 0.012, 0.136 - i * 0.011], [0.075, y - 0.004, 0.09 - i * 0.004]], [0.013, 0.016, 0.013])));
  const wrinkles = any(...[[0.17, 0.1, 0.13], [0.2, 0.08, 0.1], [0.33, 0.0, 0.13]].map(([y, z, w]) => roll([[-w, y - 0.025, z + 0.02], [0, y + 0.045, z + 0.06], [w, y - 0.025, z + 0.02]], [0.004, 0.01, 0.004])));
  return {
    sole, toe, laces,
    upper: carve(0.014, lumpy(upper, 0.008, 0.06), wrinkles),
    BROWN: marbled("#7d4f2e", "#5c381f", 0.06, 0.45), CAP: marbled("#a96b3d", "#84502b", 0.045, 0.4),
  };
})();
const cuffRing = (x, y, z) => { const r = hypot(x, z) - 0.168, h = abs(y - 0.43) - 0.066; return hypot(max(r + 0.045, 0), max(h + 0.045, 0)) - 0.045; };
const felt = marbled("#b38b62", "#8f6a45", 0.03, 0.4);
const legs = [[-0.19, -0.1], [0.185, 0.42]].map(([x, yaw]) => {
  const fit = (field) => place(field, [x, 0, 0.02], [0, yaw, 0], 1.08);
  return { x, fit, sole: fit(boot.sole), toe: fit(boot.toe), laces: fit(boot.laces), upper: fit(boot.upper),
    cuff: place(lumpy(cuffRing, 0.01, 0.06, x), [x, 0, 0]),
    trouser: lumpy(limb([x, 0.72, 0], [x, 0.49, 0], 0.15, 0.142), 0.012, 0.1) };
});
const unfit = (leg, paint) => (x, y, z) => { // paint the boot in its own frame
  const yaw = leg.x < 0 ? -0.1 : 0.42, c = cos(yaw), s = sin(yaw), dx = x - leg.x, dz = z - 0.02;
  return paint((dx * c - dz * s) / 1.08, y / 1.08, (dx * s + dz * c) / 1.08);
};

// --- Arms: knitted sleeves bend at the elbow. One hand holds a flower, one waves ---

const arms = {
  Left: { path: [[-0.27, 1.29, 0], [-0.35, 1.27, 0], [-0.53, 1.18, 0.03], [-0.625, 1.06, 0.1], [-0.615, 1.0, 0.2], [-0.585, 0.965, 0.3]], elbow: 3, radii: [0.15, 0.152, 0.152, 0.145, 0.13, 0.118] },
  Right: { path: [[0.27, 1.29, 0], [0.35, 1.27, 0], [0.52, 1.235, 0.03], [0.655, 1.265, 0.06], [0.715, 1.39, 0.1], [0.735, 1.53, 0.13]], elbow: 3, radii: [0.15, 0.15, 0.145, 0.14, 0.132, 0.12] },
};
for (const arm of Object.values(arms)) {
  arm.shoulder = arm.path[1];
  arm.wrist = arm.path.at(-1);
  arm.curve = new THREE.CatmullRomCurve3(arm.path.map((p) => new THREE.Vector3(...p)), false, "centripetal");
  arm.frames = arm.curve.computeFrenetFrames(80);
  const lengths = arm.curve.getLengths(400), total = lengths.at(-1);
  arm.at = (i) => lengths[Math.round((i / (arm.path.length - 1)) * 400)] / total; // where a path point sits along the sleeve
  arm.elbowAt = arm.at(arm.elbow);
  arm.field = roll(arm.path.slice(0, -1), [...arm.radii.slice(0, -2), 0.1], 3);
}
const sleeve = (arm) => (u, v) => { // v runs from inside the cuff up to the shoulder
  const t = v < 0.06 ? 1 : 1 - (v - 0.06) / 0.94;
  const at = arm.curve.getPointAt(t), i = min(Math.floor(t * 80), 79);
  const f = t * (arm.radii.length - 1), k = min(Math.floor(f), arm.radii.length - 2);
  let r = mix(arm.radii[k], arm.radii[k + 1], ease(0, 1, f - k));
  r *= v < 0.06 ? mix(0.4, 1, Math.sqrt(max(v, 0) / 0.06)) : 1;
  r += 0.008 * noise(u * 5 + 3, t * 7, arm.shoulder[0] * 9, 5) * ease(0.06, 0.2, v);
  const a = -u * 2 * PI, between = (list) => list[i].clone().lerp(list[i + 1], t * 80 - i).normalize();
  const n = between(arm.frames.normals), b = between(arm.frames.binormals);
  return [0, 1, 2].map((q) => at.getComponent(q) + r * (n.getComponent(q) * cos(a) + b.getComponent(q) * sin(a)));
};
const palm = (() => { // open hand, three fat fingers and a thumb; origin at the wrist
  const fingers = [[-0.055, 0.155, -0.085, 0.262, 0.045], [0.012, 0.172, 0.016, 0.297, 0.047], [0.075, 0.15, 0.115, 0.25, 0.043]];
  return join(0.022, egg([0.008, 0.095, 0], [0.108, 0.1, 0.06]), limb([0, -0.15, -0.01], [0, 0.04, 0], 0.086),
    ...fingers.map(([a, b, c, d, r]) => limb([a, b, 0.004], [c, d, 0.018], r, r * 0.93)),
    limb([-0.07, 0.07, 0.02], [-0.155, 0.135, 0.04], 0.046, 0.041), ball([-0.045, 0.06, 0.035], 0.045));
})();
const PALM_TURN = [0.1, 0, -0.16];
const wave = place(palm, arms.Right.wrist, PALM_TURN, 1.14);
const FIST = [-0.565, 0.895, 0.375];
const fist = (() => { // curled round the flower's stem
  const finger = (y, r, out) => roll([[-0.07, y, -0.01], [-0.052, y - 0.004, 0.06], [0.022, y - 0.012, 0.085 + out], [0.068, y - 0.02, 0.05]], [r, r * 1.04, r, r * 0.92]);
  return place(join(0.012, join(0.03, egg([-0.02, 0.005, -0.015], [0.1, 0.1, 0.075]), limb([-0.01, 0.05, -0.04], [-0.02, 0.12, -0.15], 0.078)),
    finger(0.06, 0.039, 0.006), finger(-0.012, 0.04, 0.01), finger(-0.08, 0.036, 0),
    roll([[0.03, 0.035, 0.0], [0.088, 0.062, 0.03], [0.094, 0.1, 0.055]], [0.04, 0.038, 0.034])), FIST, [0, 0, 0.16], 1.12);
})();
const BLOOM = [-0.478, 1.115, 0.47];
const stem = roll([[-0.46, 0.84, 0.45], [-0.45, 0.95, 0.5], [-0.478, 1.09, 0.465]], [0.021, 0.02, 0.016]);
const petals = any(...[0, 1, 2, 3, 4].map((i) => place(egg([0, 0.05, 0], [0.034, 0.041, 0.018]), BLOOM, [-0.35, 0, (i * 2 * PI) / 5 + 0.3], 1.5)));
const heart = place(egg([0, 0, 0.014], [0.032, 0.032, 0.022]), BLOOM, [-0.35, 0, 0], 1.5);

// --- Assembly ---

const LID_OPEN = -1.3, LID_SHUT = 0.9; // the lid joint's turn about x, open and shut
/** Vertex colours of one pigment. */
const paint = (geometry, hex) => geometry.setAttribute("color", new THREE.Float32BufferAttribute(Array.from({ length: geometry.attributes.position.count }, () => pigment(hex)).flat(), 3));
/** A smooth lid that slides over the eye to blink. Open, its edge tucks under the brow. */
const lidGeometry = (radius) => paint(new THREE.SphereGeometry(radius, 22, 18, 0, 2 * PI, 0, PI / 2), "#eebd9d"); // the face's skin colour
/**
 * The lash line: a low arc on the part of the shut lid that stands out of the face, laid out as seen shut,
 * then turned back into the lid's own frame. It tapers to points at both ends.
 */
function lashGeometry(radius) {
  const back = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), -LID_SHUT), segments = 24, sides = 6;
  const arc = new THREE.CatmullRomCurve3(Array.from({ length: 7 }, (_, i) => {
    const x = -0.6 + 0.2 * i, y = -0.33 + 0.75 * x * x;
    return new THREE.Vector3(x, y, Math.sqrt(1 - x * x - y * y)).multiplyScalar(radius * 1.01).applyQuaternion(back);
  }));
  const lash = new THREE.TubeGeometry(arc, segments, radius * 0.05, sides, false), p = lash.attributes.position;
  for (let j = 0; j <= segments; j++) {
    const centre = arc.getPointAt(j / segments), k = sin((PI * j) / segments) ** 0.6;
    for (let i = 0; i <= sides; i++) {
      const v = j * (sides + 1) + i;
      p.setXYZ(v, ...new THREE.Vector3().fromBufferAttribute(p, v).sub(centre).multiplyScalar(k).add(centre).toArray());
    }
  }
  return paint(lash, "#4a2a1f");
}
/** Glaze on the front of the eyeball: a cap of a sphere `angle` wide, turned `left` and `up` from straight ahead. */
function glazeCap(r, angle, hex, [left, up] = [0, 0], [w, h] = [24, 4]) {
  const g = new THREE.SphereGeometry(r, w, h, 0, 2 * PI, 0, angle).rotateX(PI / 2).rotateX(-up).rotateY(-left);
  const c = pigment(hex);
  g.setAttribute("color", new THREE.Float32BufferAttribute(Array.from({ length: g.attributes.position.count }, () => c).flat(), 3));
  return g;
}

function makeClayWalker() {
  const root = new THREE.Group();
  root.name = "ClayWalker";
  const at = { ClayWalker: [0, 0, 0] }, nodes = { ClayWalker: root };
  /** A joint at a world position. Joints are not rotated at rest, so every clip turns them the same way. */
  const joint = (name, parent, p, node = new THREE.Group()) => {
    node.name = name;
    node.position.set(...p.map((v, i) => v - at[parent][i]));
    nodes[parent].add(node);
    at[name] = p;
    return (nodes[name] = node);
  };
  /** Meshes are sculpted in world space; this hangs them on a joint. */
  const hang = (name, onto, material, ...parts) => {
    const mesh = new THREE.Mesh(parts.length > 1 ? mergeGeometries(parts, false) : parts[0], material);
    mesh.geometry.translate(...at[onto].map((v) => -v));
    mesh.name = name;
    nodes[onto].add(mesh);
    if (mesh.geometry.morphAttributes.position) mesh.updateMorphTargets();
    return mesh;
  };
  const shadow = new THREE.Mesh(new THREE.CircleGeometry(1, 48).rotateX(-PI / 2).scale(0.72, 1, 0.42).translate(0.02, 0.004, 0.1),
    new THREE.MeshBasicMaterial({ name: "Shadow", vertexColors: true, transparent: true, depthWrite: false }));
  shadow.geometry.setAttribute("color", new THREE.Float32BufferAttribute(Array.from({ length: shadow.geometry.attributes.position.count }, (_, i) =>
    [0.16, 0.1, 0.07, i ? 0 : 0.42]).flat(), 4));
  shadow.name = "Shadow";
  root.add(shadow);

  joint("Body", "ClayWalker", [0, 0.6, 0]);
  joint("Head", "Body", [0, 1.5, 0.02]);
  const neckline = (x, y, z) => ruff(...onHead([x, y, z])) / HEAD.size;
  const headAround = any(head, tongue, hair, neckline);
  const box = { lo: [-0.54, -0.5, -0.42], hi: [0.54, 0.62, 0.54] };
  const shaped = (g, tuck) => addShape(addShape(up(g), "Shut", inWorld(shut(tuck))), "Round", inWorld(round));
  hang("Face", "Head", skinClay,
    shaped(sculpt(lumpy(head, 0.005, 0.12), { ...box, cell: 0.0125, triangles: 10800, paint: skin, around: headAround, hide: hair }), 0),
    shaped(sculpt(inMouth(0.03, 0.06), { ...box, cell: 0.02, triangles: 400, paint: solid("#7e2b25"), around: headAround }), 0.07),
    shaped(sculpt(tongue, { ...box, cell: 0.012, triangles: 300, paint: solid("#e47a70"), around: headAround }), 0.07),
  );
  hang("Hair", "Head", clay, up(sculpt(hair, { ...box, cell: 0.0125, triangles: 6000, paint: ginger, around: headAround, hide: skull, smooth: 0.8 })));
  for (const [side, s] of [["Left", -1], ["Right", 1]]) {
    const eye = joint(`${side}Eye`, "Head", onHead([s * EYE[0], EYE[1], EYE[2]]));
    const white = new THREE.SphereGeometry(EYE_SIZE, 24, 10, 0, 2 * PI, 0, 0.62 * PI).rotateX(PI / 2); // the back stays inside the head
    white.setAttribute("color", new THREE.Float32BufferAttribute(Array.from({ length: white.attributes.position.count }, () => pigment("#fdf8ec")).flat(), 3));
    eye.add(new THREE.Mesh(mergeGeometries([white,
      glazeCap(EYE_SIZE * 1.006, 0.62, "#261d1b"), // a big dark pupil
      glazeCap(EYE_SIZE * 1.012, 0.2, "#ffffff", [0.27, 0.3], [16, 2]), // glints toward the key light
      glazeCap(EYE_SIZE * 1.012, 0.085, "#ffffff", [-0.25, -0.3], [12, 1]),
    ]).scale(HEAD.size, HEAD.size, HEAD.size), glaze));
    eye.children[0].name = `${side}EyeBall`;
    const lid = joint(`${side}Lid`, "Head", onHead([s * EYE[0], EYE[1], EYE[2]]));
    lid.add(Object.assign(new THREE.Mesh(lidGeometry(EYE_SIZE * 1.07 * HEAD.size), smooth), { name: `${side}LidClay` }));
    lid.rotation.x = LID_OPEN;
    // The lash line has its own joint so it can show only on a shut eye; half shut, it would float above the eye.
    const lash = joint(`${side}Lash`, "Head", onHead([s * EYE[0], EYE[1], EYE[2]]));
    lash.add(Object.assign(new THREE.Mesh(lashGeometry(EYE_SIZE * 1.07 * HEAD.size), smooth), { name: `${side}LashClay` }));
    lash.rotation.x = LID_OPEN;
    lash.scale.setScalar(0.001);
    joint(`${side}Brow`, "Head", onHead([s * BROW[0], BROW[1], front(cheeks, s * BROW[0], BROW[1])]));
    hang(`${side}BrowClay`, `${side}Brow`, clay, up(sculpt(brow(s), { lo: [-0.32, 0.15, 0.05], hi: [0.32, 0.32, 0.4], cell: 0.008, triangles: 320, paint: ginger, around: any(headAround, brow(s)) })));
  }
  joint("Headwear", "Head", onHead(HEADWEAR));

  const bodyAround = any(torso, dungarees, strap, lift(head), ...legs.map((l) => l.trouser), ruff);
  hang("Sweater", "Body", wool, knit(sweater, { columns: 34, rows: 13.57, from: 13.03, across: 68, along: 27, around: bodyAround }));
  hang("Collar", "Body", wool, knit(collar, { columns: 24, rows: 8, from: 13, across: 96, along: 12, around: any(torso, lift(head)), reach: 0.6 }));
  hang("Dungarees", "Body", worked,
    sculpt(dungarees, { lo: [-0.5, 0.5, -0.42], hi: [0.5, 1.14, 0.46], cell: 0.0135, triangles: 5000, paint: leather, around: bodyAround, hide: any(torso, ...legs.map((l) => l.trouser)) }),
    sculpt(strap, { lo: [-0.5, 0.9, -0.2], hi: [0.5, 1.52, 0.4], cell: 0.014, triangles: 1000, paint: leather, around: bodyAround, hide: torso }),
    ...[-1, 1].map((s) => {
      const x = s * 0.236, y = 1.012, z = front(strap, x, y);
      const disc = place(carve(0.006, (px, py, pz) => hypot(max(hypot(px, py) - 0.034, 0), max(abs(pz) - 0.004, 0)) - 0.012,
        ball([0, 0, 0.05], 0.044), ...[[1, 1], [1, -1], [-1, 1], [-1, -1]].map(([a, b]) => limb([a * 0.011, b * 0.011, -0.02], [a * 0.011, b * 0.011, 0.05], 0.0058))), [x, y, z + 0.008], [-0.12, s * 0.62, 0]);
      return sculpt(disc, { lo: [x - 0.06, y - 0.06, z - 0.06], hi: [x + 0.06, y + 0.06, z + 0.08], cell: 0.0042, triangles: 240, paint: solid("#e0a95c"), reach: 0.3 });
    }));

  for (const [i, side] of ["Left", "Right"].entries()) {
    const l = legs[i], whole = any(l.sole, l.toe, l.upper, l.laces), around = any(whole, l.cuff, l.trouser, pot);
    const b = { lo: [l.x - 0.3, -0.04, -0.3], hi: [l.x + 0.38, 0.62, 0.46], around };
    joint(`${side}Leg`, "ClayWalker", [l.x, 0.64, 0]);
    hang(`${side}LegClay`, `${side}Leg`, worked,
      sculpt(l.trouser, { lo: [l.x - 0.2, 0.3, -0.2], hi: [l.x + 0.2, 0.92, 0.2], cell: 0.02, triangles: 400, paint: leather, around, hide: any(pot, l.cuff) }),
      sculpt(l.cuff, { lo: [l.x - 0.22, 0.32, -0.22], hi: [l.x + 0.22, 0.54, 0.22], cell: 0.014, triangles: 560, paint: felt, around }),
      sculpt(l.upper, { ...b, cell: 0.0125, triangles: 1150, paint: unfit(l, boot.BROWN), hide: any(l.cuff, l.toe, l.sole) }),
      sculpt(l.toe, { ...b, cell: 0.0115, triangles: 520, paint: unfit(l, boot.CAP), hide: l.sole }),
      sculpt(l.sole, { ...b, cell: 0.0125, triangles: 380, paint: solid("#4b382b"), reach: 0.5 }),
      sculpt(l.laces, { ...b, cell: 0.008, triangles: 300, paint: solid("#5d4a3a"), hide: l.upper }));
  }

  for (const [side, arm] of Object.entries(arms)) {
    const upper = joint(`${side}Arm`, "Body", arm.shoulder, new THREE.Bone());
    const lower = joint(`${side}Forearm`, `${side}Arm`, arm.path[arm.elbow], new THREE.Bone());
    joint(`${side}Hand`, `${side}Forearm`, arm.wrist);
    const along = 34, across = 28;
    const g = knit(sleeve(arm), { columns: 14, rows: 16, across, along, around: torso, reach: 0.7 }); // no shade baked from its own bend: the elbow moves
    // The sleeve hangs on the body inside the jumper, then the upper arm, then the forearm. The hand turns inside the cuff.
    const weights = Array.from({ length: (along + 1) * (across + 1) }, (_, i) => {
      const v = Math.floor(i / (across + 1)) / along, t = v < 0.06 ? 1 : 1 - (v - 0.06) / 0.94;
      const body = 1 - ease(0, arm.at(1) + 0.05, t), fore = ease(arm.elbowAt - 0.13, arm.elbowAt + 0.13, t);
      return [body, max(0, 1 - body - fore), fore];
    });
    g.setAttribute("skinIndex", new THREE.Uint16BufferAttribute(weights.flatMap(() => [0, 1, 2, 0]), 4));
    g.setAttribute("skinWeight", new THREE.Float32BufferAttribute(weights.flatMap((w) => [...w, 0]), 4));
    const mesh = new THREE.SkinnedMesh(g.translate(...at.Body.map((v) => -v)), wool);
    mesh.name = `${side}Sleeve`;
    nodes.Body.add(mesh);
    root.updateMatrixWorld(true);
    mesh.bind(new THREE.Skeleton([nodes.Body, upper, lower]));
  }
  hang("Palm", "RightHand", skinClay, sculpt(lumpy(wave, 0.004, 0.06), { lo: [0.46, 1.18, -0.14], hi: [1.08, 2.0, 0.38], cell: 0.0115, triangles: 1500, paint: solid("#e9b394"), around: any(wave, arms.Right.field), reach: 0.6 }));
  const held = any(fist, stem, arms.Left.field);
  hang("Fist", "LeftHand", skinClay, sculpt(fist, { lo: [-0.82, 0.7, 0.08], hi: [-0.38, 1.16, 0.58], cell: 0.0105, triangles: 1550, paint: solid("#e9b394"), around: held, reach: 0.6 }));
  hang("Flower", "LeftHand", clay,
    sculpt(stem, { lo: [-0.54, 0.78, 0.4], hi: [-0.36, 1.14, 0.56], cell: 0.0095, triangles: 140, paint: solid("#74a850"), around: held, hide: fist }),
    sculpt(petals, { lo: [-0.64, 0.95, 0.32], hi: [-0.31, 1.28, 0.62], cell: 0.0095, triangles: 520, paint: solid("#d98468"), around: any(petals, heart), reach: 0.4 }),
    sculpt(heart, { lo: [-0.56, 1.02, 0.41], hi: [-0.4, 1.2, 0.56], cell: 0.0095, triangles: 110, paint: solid("#f7bd35"), around: any(petals, heart), reach: 0.3 }));
  return root;
}

// --- Clips. Each pose is a function of time; it is sampled 12 times a second like stop motion, then smoothed ---

const FPS = 12;
const swing = (t, cycles, phase = 0) => sin(2 * PI * (t * cycles + phase));
const pulse = (t, at, width) => max(0, 1 - abs(t - at) / width);
/** 0 before a, 1 from a + edge to b - edge, 0 again by b. */
const hump = (t, a, b, edge) => ease(a, a + edge, t) * (1 - ease(b - edge, b, t));
/** Eased through hand-set [seconds, value] keys, for the one-off clips. */
const keyed = (s, list) => {
  for (let i = 1; i < list.length; i++) if (s <= list[i][0]) return mix(list[i - 1][1], list[i][1], ease(list[i - 1][0], list[i][0], s));
  return list.at(-1)[1];
};
const blinks = (s, ...moments) => max(0, ...moments.map((m) => pulse(s, m, 0.13)));
const lerp3 = (a, b, t) => a.map((v, i) => mix(v, b[i], t));
const q = (x, y, z) => new THREE.Quaternion().setFromEuler(new THREE.Euler(x, y, z));

/** Two-joint reach: how the upper arm and forearm turn to put the wrist on `target`. */
function reach(arm, target) {
  const [S, E0, W0] = [arm.shoulder, arm.path[arm.elbow], arm.wrist].map((p) => new THREE.Vector3(...p));
  const a = E0.distanceTo(S), b = W0.distanceTo(E0), T = new THREE.Vector3(...target);
  const dir = T.clone().sub(S), d = clamp(dir.length(), abs(a - b) + 1e-3, a + b - 1e-3);
  dir.normalize();
  const side = E0.clone().sub(S);
  side.sub(dir.clone().multiplyScalar(side.dot(dir))).normalize();
  const x = (a * a - b * b + d * d) / (2 * d), E = S.clone().add(dir.clone().multiplyScalar(x)).add(side.multiplyScalar(Math.sqrt(max(a * a - x * x, 0))));
  const W = S.clone().add(dir.multiplyScalar(d));
  const frame = (along, bend) => {
    const ax = along.clone().normalize(), az = new THREE.Vector3().crossVectors(ax, bend).normalize();
    return new THREE.Matrix4().makeBasis(ax, new THREE.Vector3().crossVectors(az, ax), az);
  };
  const turn = (rest, now) => new THREE.Quaternion().setFromRotationMatrix(now.multiply(rest.invert()));
  const U0 = E0.clone().sub(S), F0 = W0.clone().sub(E0), U = E.clone().sub(S), F = W.clone().sub(E);
  const upper = turn(frame(U0, F0), frame(U, F)), forearm = turn(frame(F0, U0), frame(F, U));
  return { upper, lower: upper.clone().invert().multiply(forearm) };
}
const WRIST = { wave: arms.Right.wrist, down: [0.58, 0.93, 0.1], cheek: [0.6, 1.48, 0.3], alarm: [0.77, 1.68, 0.2] };
// Hand turns are relative to the forearm and kept small, so the wrist stays inside the cuff.
const HAND = {
  wave: new THREE.Quaternion(),
  down: q(0, 0, 0),
  cheek: new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0).applyEuler(new THREE.Euler(...PALM_TURN)), -1.3), // palm turned in to the cheek, about its own wrist
};
// Self-check: the solved arm puts the wrist on the target.
for (const target of [WRIST.down, WRIST.cheek, WRIST.alarm, WRIST.wave]) {
  const r = reach(arms.Right, target), [S, E0, W0] = [arms.Right.shoulder, arms.Right.path[arms.Right.elbow], arms.Right.wrist].map((p) => new THREE.Vector3(...p));
  const E = E0.clone().sub(S).applyQuaternion(r.upper).add(S), W = W0.clone().sub(E0).applyQuaternion(r.upper.clone().multiply(r.lower)).add(E);
  if (W.distanceTo(new THREE.Vector3(...target)) > (target === WRIST.alarm ? 0.03 : 2e-3)) throw new Error(`arm reach misses ${target} by ${W.distanceTo(new THREE.Vector3(...target)).toFixed(3)}: lands at ${W.toArray().map((v) => v.toFixed(2))}`);
}
const rightArm = (target, hand = HAND.wave) => {
  const r = reach(arms.Right, target);
  return { RightArm: { q: r.upper }, RightForearm: { q: r.lower }, RightHand: { q: hand } };
};

/**
 * `act(t, seconds)` returns, per joint, changes from rest: `move` [x, y, z], `turn` [x, y, z] radians or a
 * quaternion `q`, `size` (a number or [x, y, z]), and for the face `shapes` [Shut, Round]. t runs 0..1.
 */
function makeClip(name, seconds, act, walker, settle) {
  const count = Math.round(seconds * FPS), times = Array.from({ length: count + 1 }, (_, i) => i / FPS);
  const keys = new Map();
  const put = (track, Type, values) => (keys.get(track) ?? keys.set(track, { Type, values: [] }).get(track)).values.push(...values);
  for (let f = 0; f <= count; f++) {
    const pose = act(f / count, f / FPS);
    settle?.(pose);
    for (const [name, p] of Object.entries(pose)) {
      const node = walker.getObjectByName(name);
      if (!node) throw new Error(`${name}: no such joint`);
      if (p.move) put(`${name}.position`, THREE.VectorKeyframeTrack, node.position.clone().add(new THREE.Vector3(...p.move)).toArray());
      if (p.turn || p.q) put(`${name}.quaternion`, THREE.QuaternionKeyframeTrack, node.quaternion.clone().multiply(p.q ?? q(...p.turn)).toArray());
      if (p.size !== undefined) put(`${name}.scale`, THREE.VectorKeyframeTrack, typeof p.size === "number" ? [p.size, p.size, p.size] : p.size);
      if (p.shapes) put(`${name}.morphTargetInfluences`, THREE.NumberKeyframeTrack, p.shapes);
    }
  }
  const tracks = [...keys].map(([track, { Type, values }]) => new Type(track, times, values));
  for (const track of tracks) if (track.values.length !== times.length * track.getValueSize()) throw new Error(`${name}: ${track.name} is not set on every frame`);
  return new THREE.AnimationClip(name, count / FPS, tracks).optimize();
}

/** The face and eyes, shared by every clip. `brows` is one lift for both or [left, right]. */
function face({ shut = 0, round = 0, blink = 0, lids = 0, look = [0, 0], brows = 0, frown = 0, wide = 1 }) {
  const [left, right] = typeof brows === "number" ? [brows, brows] : brows;
  const lid = { turn: [mix(mix(0, 1.05, lids), LID_SHUT - LID_OPEN, blink), 0, 0], size: wide };
  const lash = { ...lid, size: wide * mix(0.001, 1, ease(0.75, 0.95, blink)) }; // grows out of the eye's middle, hidden, as the lid shuts
  const eye = { turn: [-look[1], look[0], 0], size: wide };
  return {
    Face: { shapes: [shut, round] },
    LeftEye: eye, RightEye: eye, LeftLid: lid, RightLid: lid, LeftLash: lash, RightLash: lash,
    LeftBrow: { move: [0, left * 0.045 - frown * 0.012, 0], turn: [0, 0, left * 0.14 - frown * 0.3] },
    RightBrow: { move: [0, right * 0.045 - frown * 0.012, 0], turn: [0, 0, frown * 0.3 - right * 0.14] },
  };
}

function makeClips(walker) {
  const rest = new Map();
  walker.updateMatrixWorld(true);
  walker.traverse((o) => rest.set(o, [o.position.clone(), o.quaternion.clone(), o.scale.clone()]));
  const reset = () => rest.forEach(([p, r, s], o) => { o.position.copy(p); o.quaternion.copy(r); o.scale.copy(s); });
  const apply = (pose) => {
    reset();
    for (const [name, p] of Object.entries(pose)) {
      const o = walker.getObjectByName(name), [p0, r0] = rest.get(o);
      if (p.move) o.position.copy(p0).add(new THREE.Vector3(...p.move));
      if (p.turn || p.q) o.quaternion.copy(r0).multiply(p.q ?? q(...p.turn));
      if (p.size !== undefined) typeof p.size === "number" ? o.scale.setScalar(p.size) : o.scale.set(...p.size);
    }
    walker.updateMatrixWorld(true);
  };
  /** A mesh's points that touch the floor at rest, in the mesh's own space. */
  const floorPoints = (mesh, below) => {
    const p = mesh.geometry.attributes.position, out = [];
    for (let i = 0; i < p.count; i++) {
      const v = new THREE.Vector3().fromBufferAttribute(p, i);
      if (v.clone().applyMatrix4(mesh.matrixWorld).y < below) out.push(v);
    }
    return out;
  };
  const lowest = (mesh, points) => min(...points.map((v) => v.clone().applyMatrix4(mesh.matrixWorld).y));
  const touching = [["LeftLeg", "LeftLegClay", 0.03], ["RightLeg", "RightLegClay", 0.03]].map(([joint, name, below]) => {
    const mesh = walker.getObjectByName(name);
    return { joint, mesh, points: floorPoints(mesh, below) };
  });
  /** Nothing sinks through the floor: a boot that would is lifted to stand on it. */
  const settle = (pose) => {
    for (const { joint } of touching) pose[joint] = { ...pose[joint], move: pose[joint]?.move ?? [0, 0, 0] };
    for (let pass = 0; pass < 3; pass++) {
      apply(pose);
      for (const { joint, mesh, points } of touching) {
        const low = lowest(mesh, points);
        if (low < 0) pose[joint].move = pose[joint].move.map((v, i) => (i === 1 ? v - low / mesh.parent.matrixWorld.elements[5] : v));
      }
    }
    reset(); // makeClip reads the rest pose off the joints
  };
  const clip = (name, seconds, act) => makeClip(name, seconds, act, walker, settle);
  const clips = [
    // Idle: waves hello, lets the arm down and ambles on the spot looking about, then waves again.
    clip("Stroll", 8, (t, s) => {
      const down = hump(s, 2.3, 8, 0.8), walk = mix(0.35, 1, down), stride = swing(t, 5);
      const lift = (k) => 0.03 * walk * max(0, swing(t, 5, k));
      const wiggle = 0.2 * sin(2 * PI * 2.5 * s) * (1 - ease(1.8, 2.3, s));
      return {
        ClayWalker: { move: [0.04 * swing(t, 1), 0, 0], turn: [0, 0.12 * swing(t, 1, 0.15), 0] },
        LeftLeg: { move: [0, lift(0.25), 0], turn: [0.22 * walk * stride, 0, 0] },
        RightLeg: { move: [0, lift(0.75), 0], turn: [-0.22 * walk * stride, 0, 0] },
        Body: { move: [0, 0.016 * walk * abs(swing(t, 5, 0.25)), 0], turn: [0.02, 0.05 * walk * stride, 0.04 * walk * stride] },
        Head: { turn: [0.04 * swing(t, 2, 0.2), 0.18 * swing(t, 1, 0.4) * down, -0.03 * walk * stride + 0.05 * swing(t, 1, 0.1)] },
        LeftArm: { turn: [-0.06 * walk * stride, 0, 0] },
        ...rightArm(lerp3([WRIST.wave[0] + 0.05 * wiggle, WRIST.wave[1], WRIST.wave[2]], [WRIST.down[0], WRIST.down[1], WRIST.down[2] - 0.08 * stride], down),
          q(0, 0, wiggle).slerp(HAND.down, down)),
        ...face({ shut: mix(0.04, 0.3, down), look: [0.22 * swing(t, 1, 0.45) * down, 0.04 * down], brows: 0.3 * (1 - down), blink: blinks(s, 1.5, 4.25, 6.5) }),
      };
    }),
    // Thinking: rests his cheek on his hand, taps it and looks up, mouth pursed.
    clip("Think", 4, (t, s) => {
      const tapping = hump(s, 0.4, 1.6, 0.15) + hump(s, 2.4, 3.3, 0.15), sway = swing(t, 1);
      return {
        Body: { move: [0.015 * sway, 0, 0], turn: [0.01, -0.06 + 0.03 * sway, -0.02 * sway] },
        Head: { turn: [-0.07 + 0.02 * swing(t, 2), -0.1 + 0.04 * sway, -0.17 + 0.025 * swing(t, 1, 0.25)] }, // tipped onto the hand
        ...rightArm([WRIST.cheek[0], WRIST.cheek[1] + 0.008 * tapping * swing(t, 8), WRIST.cheek[2]], q(0, 0, 0.1 * tapping * max(0, swing(t, 8, 0.25))).multiply(HAND.cheek)),
        ...face({ shut: 0.72, round: 0.3 + 0.1 * swing(t, 2), lids: 0.28, look: [-0.2 + 0.05 * sway, 0.22], brows: [0.65, -0.05], blink: blinks(s, 2, 3.75) }),
      };
    }),
    // Speaking: jaw flaps in syllables, brows and hand beat out the stresses.
    clip("Talk", 3, (t, s) => {
      const beat = max(0, swing(t, 3)), word = 0.5 + 0.5 * swing(t, 13) * (0.75 + 0.25 * swing(t, 3, 0.2));
      return {
        Body: { move: [0, 0.012 * beat, 0], turn: [0.02 * beat, 0.04 * swing(t, 1), 0.02 * swing(t, 2)] },
        Head: { turn: [0.05 * swing(t, 3, 0.1), 0.08 * swing(t, 1, 0.3), 0.15 + 0.05 * swing(t, 2, 0.4)] }, // cocked to one side
        ...rightArm([0.7 + 0.04 * swing(t, 2), 1.38 + 0.06 * beat, 0.27 + 0.05 * swing(t, 1)], q(0.1 * beat, 0, 0.09 * swing(t, 2, 0.25))),
        ...face({ shut: mix(0.15, 0.85, word), round: 0.2 * max(0, swing(t, 5, 0.3)), brows: 0.2 + 0.35 * beat, look: [0.05 * swing(t, 1), 0], blink: blinks(s, 1, 2.5) }),
      };
    }),
    // Working: marches on the spot, jaw set.
    clip("Work", 2, (t, s) => {
      const L = max(0, swing(t, 2)), R = max(0, swing(t, 2, 0.5));
      return {
        LeftLeg: { move: [0, 0.11 * L, 0.03 * L], turn: [-0.32 * L, 0, 0] },
        RightLeg: { move: [0, 0.11 * R, 0.03 * R], turn: [-0.32 * R, 0, 0] },
        Body: { move: [0, 0.03 * (L + R) - 0.015, 0.01], turn: [0.07, 0.06 * (L - R), 0.035 * (R - L)] },
        Head: { turn: [-0.04 + 0.04 * (L + R), -0.05 * (L - R), 0.03 * (L - R)] },
        LeftArm: { turn: [-0.16 * R, 0, 0] },
        ...rightArm([WRIST.down[0] + 0.02, WRIST.down[1] + 0.06 * L, WRIST.down[2] + 0.2 * (L - R)], HAND.down),
        ...face({ shut: 0.62, frown: 0.55, lids: 0.55, brows: -0.05, look: [0, -0.04], blink: blinks(s, 1) }),
      };
    }),
    // Error: crouches, jumps with fright, lands and stays wide-eyed.
    clip("Startled", 1.75, (t, s) => {
      const squash = keyed(s, [[0, 0], [0.17, 1], [0.3, -0.4], [0.5, 0], [0.6, 0.7], [0.8, -0.15], [1.0, 0]]);
      const u = clamp((s - 0.26) / 0.28), air = 4 * u * (1 - u), alarm = ease(0.1, 0.35, s);
      return {
        Shadow: { size: 1 - 0.25 * air },
        Body: { move: [0, 0.07 * air - 0.03 * max(0, squash), 0], turn: [-0.05 * alarm, 0, 0], size: [1 + 0.05 * squash, 1 - 0.07 * squash, 1 + 0.05 * squash] },
        LeftLeg: { move: [0, 0.07 * air, 0], turn: [-0.12 * air, 0, 0.1 * air] },
        RightLeg: { move: [0, 0.07 * air, 0], turn: [0.1 * air, 0, -0.1 * air] },
        Head: { move: [0, 0.012 * alarm, -0.015 * alarm], turn: [-0.06 * alarm + 0.03 * air, 0, 0] },
        LeftArm: { turn: [-0.22 * keyed(s, [[0.15, 0], [0.4, 1], [0.8, 0.35]]), 0, 0.05 * air] },
        ...rightArm(lerp3(WRIST.wave, WRIST.alarm, keyed(s, [[0.12, 0], [0.35, 1]])), q(-0.06 * alarm, 0, 0.1 * air)),
        ...face({ wide: 1 + 0.2 * alarm, round: alarm, shut: 0.4 * alarm, brows: 1.1 * alarm,
          look: [0.12 * keyed(s, [[0.9, 0], [1.05, -1], [1.3, -1], [1.42, 1], [1.62, 0]]), 0.03] }),
      };
    }),
    // Offline: yawns, then dozes off standing up.
    clip("Rest", 2.5, (t, s) => {
      const yawn = hump(s, 0.05, 0.95, 0.3), doze = ease(0.7, 1.5, s);
      return {
        Body: { move: [0, -0.025 * doze, 0], turn: [0.035 * doze, 0, 0.025 * doze] },
        Head: { turn: [-0.14 * yawn + 0.24 * doze, 0.05 * doze, 0.09 * doze] },
        ...rightArm(WRIST.down, HAND.down), // arm down from the start: a raised open hand reads as a wave
        ...face({ round: 0.95 * yawn, shut: mix(0.1, 0.92, doze) * (1 - yawn) + 0.05 * yawn, lids: 0.75 * yawn, blink: doze, brows: 0.35 * yawn - 0.1 * doze }),
      };
    }),
  ];
  reset();
  walker.updateMatrixWorld(true);
  return clips;
}

/** The box the clips move through, measured the way the web host checks a frame: 30 times a second. */
function travel(walker, clips) {
  travel.log = {};
  // Size boxes the way GLTFLoader does: the shape at rest, grown both ways by its largest morph displacement.
  walker.traverse((o) => {
    const g = o.geometry;
    if (!g?.morphAttributes.position) return;
    g.boundingBox = new THREE.Box3().setFromBufferAttribute(g.attributes.position);
    const most = new THREE.Vector3();
    for (const m of g.morphAttributes.position) most.max(new THREE.Box3().setFromBufferAttribute(m).max.max(new THREE.Box3().setFromBufferAttribute(m).min.negate()));
    g.boundingBox.expandByVector(most);
  });
  const mixer = new THREE.AnimationMixer(walker), box = new THREE.Box3(), all = new THREE.Box3();
  for (const clip of clips) {
    const action = mixer.clipAction(clip).play(), steps = Math.max(1, Math.ceil(clip.duration * 30));
    for (let i = 0; i <= steps; i++) {
      mixer.setTime((clip.duration * i) / steps);
      all.union(box.setFromObject(walker));
      if (process.env.TRAVEL) walker.traverse((o) => {
        if (!o.geometry) return;
        const b = new THREE.Box3().setFromObject(o, false), k = `${clip.name}`;
        for (const [axis, v, side] of [["x", b.min.x, "min"], ["x", b.max.x, "max"], ["y", b.min.y, "min"], ["y", b.max.y, "max"], ["z", b.min.z, "min"], ["z", b.max.z, "max"]]) {
          const key = `${k} ${side} ${axis}`, worse = side === "min" ? v < (travel.log[key]?.[0] ?? Infinity) : v > (travel.log[key]?.[0] ?? -Infinity);
          if (worse) travel.log[key] = [v, o.name, ((clip.duration * i) / steps).toFixed(2)];
        }
      });
    }
    action.stop();
  }
  mixer.stopAllAction();
  if (process.env.TRAVEL) for (const [k, [v, n, at]] of Object.entries(travel.log)) console.log(k.padEnd(16), v.toFixed(3), n, at);
  return all;
}

// --- Hat: a felt flat cap with a stiff peak, sculpted on the head and handed over in the Headwear joint's space ---

const HEADWEAR = [0, 0.4, -0.02]; // where the joint sits on the head
/** Where a field's top surface is above (x, z). */
const top = (field, x, z) => {
  let y = 1;
  for (let i = 0; i < 80; i++) y -= field(x, y, z) * 0.8;
  return y;
};
const band = (x, y, z) => 0.27 + 0.1 * z - y; // the cap stops at this tilted line round the head
const crownShape = join(0.08, // a band hugging the hair, puffed out above it and pulled forward over the peak
  (x, y, z) => max((hypot(x / 0.32, (z + 0.01) / 0.31) - 1) * 0.31, 0.2 - y, y - 0.44),
  egg([0, 0.44, 0.04], [0.44, 0.16, 0.44]));
const crown = (() => {
  const seams = [0.35, 1.4, 2.45, 3.5, 4.55, 5.6].map((a) => roll([0, 0.45, 0.86].map((r) => { // each seam stops on the top, short of the crown's edge
    const x = 0.39 * r * cos(a), z = 0.04 + 0.38 * r * sin(a);
    return [x, top(crownShape, x, z) + 0.004, z];
  }), [0.003, 0.008, 0.004]));
  return carve(0.01, overlap(0.03, lumpy(crownShape, 0.008, 0.08), band), ...seams);
})();
const peak = overlap(0.012, (x, y, z) => abs(egg([0, 0.215, 0.05], [0.41, 0.1, 0.49])(x, y, z)) - 0.013, (x, y, z) => 0.3 - z, (x, y, z) => 0.2 - y); // the top of a flattened egg
const button = ball([0, top(crownShape, 0, 0.04) - 0.006, 0.04], 0.03);

function makeHat() {
  const hat = new THREE.Group();
  hat.name = "ClayWalkerHat";
  // Hair may stick out under the band, but none may come through the felt above it.
  let poking = 0;
  for (let x = -0.45; x <= 0.45; x += 0.015) for (let y = 0.3; y <= 0.62; y += 0.015) for (let z = -0.4; z <= 0.45; z += 0.015)
    if (hair(x, y, z) < 0 && band(x, y, z) < -0.08 && crown(x, y, z) > -0.004) poking++;
  if (poking && process.env.POKE) {
    const bins = {};
    for (let x = -0.45; x <= 0.45; x += 0.015) for (let y = 0.3; y <= 0.62; y += 0.015) for (let z = -0.4; z <= 0.45; z += 0.015)
      if (hair(x, y, z) < 0 && band(x, y, z) < -0.08 && crown(x, y, z) > -0.004) { const k = [x, y, z].map((v) => Math.round(v * 10) / 10).join(","); bins[k] = (bins[k] ?? 0) + 1; }
    console.log(Object.entries(bins).sort((p, q) => q[1] - p[1]).slice(0, 25).map(([k, n]) => `${k}:${n}`).join("  "));
  }
  if (poking) throw new Error(`${poking} hair samples poke through the cap`);
  const around = any(crown, peak, button, hair, head);
  const box = { lo: [-0.5, 0.15, -0.48], hi: [0.5, 0.72, 0.62], around };
  const g = up(mergeGeometries([
    sculpt(crown, { ...box, cell: 0.0115, triangles: 3000, paint: marbled("#e9ad3c", "#c98a22", 0.05, 0.4), hide: skull }),
    sculpt(peak, { ...box, cell: 0.0085, triangles: 900, paint: marbled("#7c4b2b", "#5d361d", 0.06, 0.4), reach: 0.6 }),
    sculpt(button, { ...box, cell: 0.006, triangles: 140, paint: solid("#c48a2c"), reach: 0.4 }),
  ])).translate(...onHead(HEADWEAR).map((v) => -v));
  const cap = new THREE.Mesh(g, worked);
  cap.name = "FlatCap";
  hat.add(cap);
  return hat;
}

// --- Export ---

const exporter = new GLTFExporter();
exporter.register((writer) => ({ afterParse() { writer.json.skins?.forEach((skin, i) => { skin.name = `SleeveSkin${i}`; }); } }));
async function exportBinary(scene, animations, filename) {
  await writeFile(path(here, filename), Buffer.from(await exporter.parseAsync(scene, { binary: true, trs: true, animations })));
}

const started = performance.now();
const walker = makeClayWalker();
let triangles = 0;
walker.traverse((node) => {
  if (!node.geometry) return;
  triangles += node.geometry.index.count / 3;
  if (process.env.COUNTS) console.log(node.name.padEnd(16), node.geometry.index.count / 3);
});
if (triangles > 50000) throw new Error(`${triangles} triangles: the host allows 50000`);
const clips = makeClips(walker);
await exportBinary(walker, clips, "body.glb");
const moved = travel(walker, clips), { frame } = JSON.parse(await readFile(path(here, "local.clay-walker.json"), "utf8")).visual;
const allowed = new THREE.Box3().setFromCenterAndSize(new THREE.Vector3(...frame.center), new THREE.Vector3(...frame.size));
const cm = (v) => v.toArray().map((c) => Math.round(c * 100) / 100);
console.log(`Clips move through ${cm(moved.min)} .. ${cm(moved.max)}; samples ${clips.reduce((n, c) => n + c.tracks.reduce((m, k) => m + k.times.length * (k.name.endsWith("morphTargetInfluences") ? 2 : 1), 0), 0)}`);
if (!allowed.containsBox(moved)) throw new Error("the frame in local.clay-walker.json does not hold every clip");
await exportBinary(makeHat(), [], "headwear.glb");
if (spawnSync("python3", [path(here, "draw-poster.py"), path(here, "poster.png")], { stdio: "inherit" }).status !== 0) throw new Error("draw-poster.py failed");
console.log(`Wrote body.glb (${triangles} triangles), headwear.glb and poster.png in ${((performance.now() - started) / 1000).toFixed(1)} s`);
