// Sculpting kit for the clay walker: distance fields in, clay and knitted meshes out.
// Authoring only. The app never loads this file.
import * as THREE from "three";
import { MeshoptSimplifier } from "three/addons/libs/meshopt_simplifier.module.js";
import { deflateSync } from "node:zlib";

await MeshoptSimplifier.ready;

const { abs, ceil, cos, floor, hypot, max, min, sin, sqrt, PI } = Math;
export const clamp = (v, a = 0, b = 1) => min(b, max(a, v));
export const mix = (a, b, t) => a + (b - a) * t;
export const ease = (a, b, v) => {
  const t = clamp((v - a) / (b - a));
  return t * t * (3 - 2 * t);
};

// Colors are picked as they should look on screen. The app's lights add up to about 1.23 on a
// surface facing the camera, so the stored pigment is that much darker.
export const pigment = (hex) => new THREE.Color(hex).toArray().map((c) => c / 1.23);
export const blendPigment = (a, b, t) => a.map((c, i) => mix(c, b[i], t));

// --- Noise ---

function hash(x, y, z) {
  let h = Math.imul(x, 0x27d4eb2d) ^ Math.imul(y, 0x165667b1) ^ Math.imul(z, 0x9e3779b1);
  h = Math.imul(h ^ (h >>> 15), 0x85ebca6b);
  h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

/** Smooth noise from -1 to 1. `wrap` makes it repeat, for tiling textures. */
export function noise(x, y, z = 0, wrap = 0, wrapY = wrap) {
  const ix = floor(x), iy = floor(y), iz = floor(z);
  const s = (t) => t * t * t * (t * (t * 6 - 15) + 10);
  const u = s(x - ix), v = s(y - iy), w = s(z - iz);
  const m = (i, n) => (n ? ((i % n) + n) % n : i);
  const at = (a, b, c) => hash(m(ix + a, wrap), m(iy + b, wrapY), iz + c);
  const plane = (c) => mix(mix(at(0, 0, c), at(1, 0, c), u), mix(at(0, 1, c), at(1, 1, c), u), v);
  return mix(plane(0), plane(1), w) * 2 - 1;
}

// --- Distance fields: each shape is a function (x, y, z) => distance to its surface ---

export const egg = ([cx, cy, cz], [rx, ry, rz]) => (x, y, z) => {
  const a = (x - cx) / rx, b = (y - cy) / ry, c = (z - cz) / rz;
  const k = sqrt((a * a) / (rx * rx) + (b * b) / (ry * ry) + (c * c) / (rz * rz));
  const r = sqrt(a * a + b * b + c * c);
  return k > 1e-9 ? (r * (r - 1)) / k : -min(rx, ry, rz);
};
export const ball = (c, r) => (x, y, z) => sqrt((x - c[0]) ** 2 + (y - c[1]) ** 2 + (z - c[2]) ** 2) - r;

export const limb = (a, b, ra, rb = ra) => {
  const [dx, dy, dz] = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
  const len = dx * dx + dy * dy + dz * dz || 1e-9;
  return (x, y, z) => {
    const px = x - a[0], py = y - a[1], pz = z - a[2];
    const t = clamp((px * dx + py * dy + pz * dz) / len);
    return sqrt((px - dx * t) ** 2 + (py - dy * t) ** 2 + (pz - dz * t) ** 2) - mix(ra, rb, t);
  };
};

/** A rolled sausage of clay through `points`, with a radius at each point. */
export function roll(points, radii, steps = 4) {
  const curve = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(...p)));
  const n = (points.length - 1) * steps;
  const radius = (t) => {
    const f = t * (radii.length - 1), i = min(floor(f), radii.length - 2);
    return mix(radii[i], radii[i + 1], ease(0, 1, f - i));
  };
  const at = Array.from({ length: n + 1 }, (_, i) => curve.getPoint(i / n).toArray());
  return any(...at.slice(1).map((p, i) => limb(at[i], p, radius(i / n), radius((i + 1) / n))));
}

export const slab = ([cx, cy, cz], [hx, hy, hz], r = 0) => (x, y, z) => {
  const a = abs(x - cx) - hx + r, b = abs(y - cy) - hy + r, c = abs(z - cz) - hz + r;
  return hypot(max(a, 0), max(b, 0), max(c, 0)) + min(max(a, b, c), 0) - r;
};

export const any = (...fields) => (x, y, z) => {
  let d = Infinity;
  for (const f of fields) d = min(d, f(x, y, z));
  return d;
};
const soften = (a, b, k) => {
  const h = max(k - abs(a - b), 0) / k;
  return min(a, b) - (h * h * k) / 4;
};
/** Press shapes together; `k` is how far the seam is smoothed over. */
export const join = (k, ...fields) => (x, y, z) => fields.reduce((d, f) => soften(d, f(x, y, z), k), 1e3);
/** Cut `tool` out of `from`, rounding the edge by `k`. */
export const carve = (k, from, ...tools) => (x, y, z) =>
  tools.reduce((d, f) => -soften(-d, f(x, y, z), k), from(x, y, z));
export const overlap = (k, ...fields) => (x, y, z) => -fields.reduce((d, f) => soften(d, -f(x, y, z), k), 1e3);

/** Move and turn a shape that was built around the origin. */
export function place(field, at, turn = [0, 0, 0], scale = 1) {
  const m = new THREE.Matrix4()
    .compose(new THREE.Vector3(...at), new THREE.Quaternion().setFromEuler(new THREE.Euler(...turn)), new THREE.Vector3(1, 1, 1))
    .invert().elements;
  return (x, y, z) => scale * field(
    (m[0] * x + m[4] * y + m[8] * z + m[12]) / scale,
    (m[1] * x + m[5] * y + m[9] * z + m[13]) / scale,
    (m[2] * x + m[6] * y + m[10] * z + m[14]) / scale,
  );
}
export const mirror = (field) => (x, y, z) => field(-x, y, z);
/** The same shape on both sides of the body. */
export const both = (field) => (x, y, z) => min(field(x, y, z), field(-x, y, z));
/** Hand-made lumps: pushes the surface in and out by `amount`. */
export const lumpy = (field, amount, size, seed = 0) => (x, y, z) =>
  field(x, y, z) + amount * noise(x / size + seed, y / size, z / size);

export function slope(field, x, y, z, e) {
  const g = [
    field(x + e, y, z) - field(x - e, y, z),
    field(x, y + e, z) - field(x, y - e, z),
    field(x, y, z + e) - field(x, y, z - e),
  ];
  const l = hypot(...g) || 1;
  return [g[0] / l, g[1] / l, g[2] / l, l / (2 * e)];
}

// --- Baked shade: the app lights mascots without shadows, so creases are darkened here ---

const rays = Array.from({ length: 16 }, (_, i) => {
  const up = 1 - ((i + 0.5) / 16) * 0.92, a = i * 2.39996;
  const r = sqrt(1 - up * up);
  return [cos(a) * r, sin(a) * r, up];
});
function openness(field, x, y, z, n, reach = 1) {
  const [tx, ty, tz] = abs(n[1]) < 0.9 ? [n[2], 0, -n[0]] : [0, -n[2], n[1]];
  const l = hypot(tx, ty, tz), t = [tx / l, ty / l, tz / l];
  const b = [n[1] * t[2] - n[2] * t[1], n[2] * t[0] - n[0] * t[2], n[0] * t[1] - n[1] * t[0]];
  let seen = 0, total = 0;
  for (const [p, q, up] of rays) {
    const d = [0, 1, 2].map((i) => t[i] * p + b[i] * q + n[i] * up);
    let light = 1;
    for (const r of [0.03, 0.08, 0.17, 0.32]) {
      const s = r * reach;
      light = min(light, (3 * field(x + d[0] * s + n[0] * 0.004, y + d[1] * s + n[1] * 0.004, z + d[2] * s + n[2] * 0.004)) / s);
      if (light <= 0) break;
    }
    seen += max(light, 0) * up;
    total += up;
  }
  return seen / total;
}
/** Shade bounces between walls of the same clay, so deep creases stay warm instead of going grey. */
function shadeClay(color, open, down) {
  const sky = open;
  return color.map((v, i) => {
    const c = v * (1 + down * [0.34, 0.26, 0.2][i]); // light bouncing up off the ground
    const a = 2.0404 * c - 0.3324, b = -4.7951 * c + 0.6417, d = 2.7552 * c + 0.6903;
    return c * max(sky, ((sky * a + b) * sky + d) * sky);
  });
}

// --- Meshes ---

const CORNERS = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [0, 0, 1], [1, 0, 1], [0, 1, 1], [1, 1, 1]];
const EDGES = [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]];

/** Surface nets: one vertex per grid cell the surface passes through. */
function net(field, lo, hi, cell) {
  const [nx, ny, nz] = lo.map((v, i) => ceil((hi[i] - v) / cell) + 1);
  const at = (i, j, k) => i + nx * (j + ny * k);
  const d = new Float32Array(nx * ny * nz);
  const B = 4; // whole blocks the surface cannot reach are filled without sampling every corner
  for (let K = 0; K < nz; K += B) for (let J = 0; J < ny; J += B) for (let I = 0; I < nx; I += B) {
    const mid = field(...[I, J, K].map((v, a) => lo[a] + (v + (B - 1) / 2) * cell));
    const far = abs(mid) > cell * B * 1.6;
    for (let k = K; k < min(K + B, nz); k++) for (let j = J; j < min(J + B, ny); j++) for (let i = I; i < min(I + B, nx); i++) {
      const v = far ? mid : field(lo[0] + i * cell, lo[1] + j * cell, lo[2] + k * cell);
      d[at(i, j, k)] = v;
      if (v < 0 && (!i || !j || !k || i === nx - 1 || j === ny - 1 || k === nz - 1)) {
        throw new Error(`shape pokes out of its box at ${[i, j, k].map((c, a) => (lo[a] + c * cell).toFixed(2))}`);
      }
    }
  }
  const id = new Int32Array(d.length).fill(-1);
  const points = [], faces = [];
  for (let k = 0; k < nz - 1; k++) for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    const v = CORNERS.map((c) => d[at(i + c[0], j + c[1], k + c[2])]);
    const sum = [0, 0, 0];
    let hits = 0;
    for (const [a, b] of EDGES) {
      if (v[a] < 0 === v[b] < 0) continue;
      const t = v[a] / (v[a] - v[b]);
      for (let q = 0; q < 3; q++) sum[q] += mix(CORNERS[a][q], CORNERS[b][q], t);
      hits++;
    }
    if (!hits) continue;
    id[at(i, j, k)] = points.length / 3;
    let p = [i, j, k].map((c, q) => lo[q] + (c + sum[q] / hits) * cell);
    for (let pass = 0; pass < 3; pass++) {
      const [gx, gy, gz, steep] = slope(field, ...p, cell * 0.2);
      const step = clamp(field(...p) / max(steep, 0.3), -cell * 0.4, cell * 0.4);
      p = [p[0] - gx * step, p[1] - gy * step, p[2] - gz * step];
    }
    points.push(...p);
  }
  const strides = [1, nx, nx * ny];
  for (let k = 1; k < nz - 1; k++) for (let j = 1; j < ny - 1; j++) for (let i = 1; i < nx - 1; i++) {
    const o = at(i, j, k);
    for (let a = 0; a < 3; a++) {
      const inside = d[o] < 0;
      if (inside === d[o + strides[a]] < 0) continue;
      const b = strides[(a + 1) % 3], c = strides[(a + 2) % 3];
      const q = [id[o - b - c], id[o - c], id[o], id[o - b]];
      if (!inside) q.reverse();
      faces.push(q[0], q[1], q[2], q[0], q[2], q[3]);
    }
  }
  return { points: new Float32Array(points), faces: new Uint32Array(faces) };
}

/**
 * Turn a distance field into a clay mesh.
 * `triangles` is the budget, `paint` picks the pigment, `around` is everything that can shade it,
 * `hide` removes surface buried inside another shape, `grain` is texture tiles per unit.
 */
export function sculpt(field, { lo, hi, cell, triangles, paint, around = field, hide, grain = 2.4, reach = 1, smooth = 0.5 }) {
  let { points, faces } = net(field, lo, hi, cell);
  if (hide) {
    const buried = Array.from({ length: points.length / 3 }, (_, i) => hide(points[i * 3], points[i * 3 + 1], points[i * 3 + 2]) < -0.012);
    const kept = [];
    for (let i = 0; i < faces.length; i += 3) {
      if (!(buried[faces[i]] && buried[faces[i + 1]] && buried[faces[i + 2]])) kept.push(faces[i], faces[i + 1], faces[i + 2]);
    }
    faces = new Uint32Array(kept);
  }
  const normalAt = (x, y, z) => slope(field, x, y, z, cell * smooth).slice(0, 3);
  if (triangles * 3 < faces.length) {
    const normals = new Float32Array(points.length);
    for (let i = 0; i < points.length; i += 3) normals.set(normalAt(points[i], points[i + 1], points[i + 2]), i);
    // Mascots face the camera, so the far side is measured smaller and gives up its triangles first.
    const from = lo[2] + (hi[2] - lo[2]) * 0.25, to = lo[2] + (hi[2] - lo[2]) * 0.6;
    const near = (i) => mix(0.4, 1, ease(from, to, points[i - (i % 3) + 2]));
    [faces] = MeshoptSimplifier.simplifyWithAttributes(faces, points.map((v, i) => v * near(i)), 3, normals.map((v, i) => v * near(i)), 3, [0.35, 0.35, 0.35], null, triangles * 3, 1, []);
  }
  // Clay grain is projected from the side each triangle faces; corners shared by two sides are split.
  const seen = new Map(), out = { position: [], normal: [], uv: [], color: [] }, index = [];
  const shaded = new Map();
  for (let f = 0; f < faces.length; f += 3) {
    const p = [0, 1, 2].map((c) => [...points.subarray(faces[f + c] * 3, faces[f + c] * 3 + 3)]);
    const u = p[1].map((v, i) => v - p[0][i]), w = p[2].map((v, i) => v - p[0][i]);
    const n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]].map(abs);
    const side = n[2] * 1.2 >= max(n[0], n[1]) ? 2 : n[0] > n[1] ? 0 : 1;
    for (let c = 0; c < 3; c++) {
      const v = faces[f + c], key = v * 3 + side;
      if (!seen.has(key)) {
        if (!shaded.has(v)) {
          const normal = normalAt(...p[c]);
          shaded.set(v, { normal, color: shadeClay(paint(...p[c], normal), openness(around, ...p[c], normal, reach), max(0, -normal[1])) });
        }
        const { normal, color } = shaded.get(v);
        seen.set(key, out.position.length / 3);
        out.position.push(...p[c]);
        out.normal.push(...normal);
        out.color.push(...color);
        out.uv.push(p[c][side === 0 ? 2 : 0] * grain, -p[c][side === 1 ? 2 : 1] * grain);
      }
      index.push(seen.get(key));
    }
  }
  return geometry(out, index);
}

function geometry(out, index) {
  const g = new THREE.BufferGeometry();
  for (const [name, size] of [["position", 3], ["normal", 3], ["uv", 2], ["color", 3]]) {
    g.setAttribute(name, new THREE.Float32BufferAttribute(out[name], size));
  }
  g.setIndex(index);
  return g;
}

/**
 * A knitted surface. `surface(u, v)` maps around (0..1) and along (0..1) to a point.
 * `columns` and `rows` count stitches; `from` is the first row of the stripe pattern.
 */
export function knit(surface, { columns, rows, from = 0, across, along, around, shade = 1, reach = 1 }) {
  const out = { position: [], normal: [], uv: [], color: [] }, index = [];
  const e = 1e-3;
  for (let j = 0; j <= along; j++) for (let i = 0; i <= across; i++) {
    const u = i / across + 0.07 * sin((i / across) * 2 * PI), v = j / along; // stitches crowd the front
    const p = surface(u, v);
    const du = surface(u + e, v).map((c, q) => c - surface(u - e, v)[q]);
    const dv = surface(u, min(v + e, 1)).map((c, q) => c - surface(u, max(v - e, 0))[q]);
    const n = [du[1] * dv[2] - du[2] * dv[1], du[2] * dv[0] - du[0] * dv[2], du[0] * dv[1] - du[1] * dv[0]];
    const l = hypot(...n) || 1;
    const normal = n.map((c) => c / l);
    const open = around ? openness(around, ...p.map((c, q) => c + normal[q] * 0.012), normal, reach) : 1;
    const light = mix(1, open, 0.9) * shade;
    out.position.push(...p);
    out.normal.push(...normal);
    out.uv.push((u * columns) / KNIT.columns, (from + v * rows) / KNIT.rows);
    out.color.push(light * 0.98, light * 0.99, light);
    if (i < across && j < along) {
      const a = j * (across + 1) + i, b = a + across + 1;
      index.push(a, a + 1, b, a + 1, b + 1, b);
    }
  }
  return geometry(out, index);
}

/** Store a bent copy of the mesh as a shape that clips can dial in. */
export function addShape(g, name, warp) {
  const p = g.attributes.position, n = g.attributes.normal, e = 1e-3;
  const move = new Float32Array(p.count * 3), turn = new Float32Array(p.count * 3);
  for (let i = 0; i < p.count; i++) {
    const a = [p.getX(i), p.getY(i), p.getZ(i)], b = warp(...a);
    const [x, y, z] = [0, 1, 2].map((q) => warp(...a.map((v, r) => (r === q ? v + e : v))).map((v, r) => (v - b[r]) / e));
    const J = new THREE.Matrix3().set(x[0], y[0], z[0], x[1], y[1], z[1], x[2], y[2], z[2]);
    const m = new THREE.Vector3().fromBufferAttribute(n, i);
    if (abs(J.determinant()) > 0.02) m.applyMatrix3(J.invert().transpose()).normalize();
    move.set(b.map((v, q) => v - a[q]), i * 3);
    turn.set([m.x - n.getX(i), m.y - n.getY(i), m.z - n.getZ(i)], i * 3);
  }
  g.morphTargetsRelative = true;
  (g.morphAttributes.position ??= []).push(Object.assign(new THREE.Float32BufferAttribute(move, 3), { name }));
  (g.morphAttributes.normal ??= []).push(Object.assign(new THREE.Float32BufferAttribute(turn, 3), { name }));
  return g;
}

// --- Textures ---

function texture(size, color, colorSpace = THREE.NoColorSpace) {
  const data = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    data.set([...color(x / size, y / size).map((c) => Math.round(clamp(c) * 255)), 255], (y * size + x) * 4);
  }
  const t = new THREE.DataTexture(data, size, size, THREE.RGBAFormat);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.magFilter = THREE.LinearFilter;
  t.minFilter = THREE.LinearMipmapLinearFilter;
  t.colorSpace = colorSpace;
  t.needsUpdate = true;
  return t;
}
/** A bump map from a height function that repeats over 0..1. */
function relief(size, height, depth) {
  const h = Float32Array.from({ length: size * size }, (_, i) => height((i % size) / size, floor(i / size) / size));
  const at = (x, y) => h[((y + size) % size) * size + ((x + size) % size)];
  return texture(size, (u, v) => {
    const i = Math.round(u * size), j = Math.round(v * size);
    const x = (at(i - 1, j) - at(i + 1, j)) * (size / 2) * depth;
    const y = (at(i, j + 1) - at(i, j - 1)) * (size / 2) * depth;
    const l = hypot(x, y, 1);
    return [x / l / 2 + 0.5, y / l / 2 + 0.5, 1 / l / 2 + 0.5];
  });
}

/** Round dots scattered over a repeating tile: 1 in a dot, 0 outside. */
function dots(u, v, cells, chance, seed, size) {
  const x = u * cells, y = v * cells;
  let best = 0;
  for (let j = floor(y) - 1; j <= floor(y) + 1; j++) for (let i = floor(x) - 1; i <= floor(x) + 1; i++) {
    const a = ((i % cells) + cells) % cells, b = ((j % cells) + cells) % cells;
    if (hash(a, b, seed) > chance) continue;
    const r = size * (0.5 + hash(a, b, seed + 3));
    const d = hypot(x - i - 0.3 - 0.4 * hash(a, b, seed + 1), (y - j - 0.3 - 0.4 * hash(a, b, seed + 2)) * 1.3);
    best = max(best, 1 - ease(r * 0.6, r, d));
  }
  return best;
}
const scratches = Array.from({ length: 34 }, (_, i) => {
  const a = hash(i, 2, 70) * PI * 2, long = 0.03 + 0.1 * hash(i, 3, 70) ** 2;
  return { x: hash(i, 0, 70), y: hash(i, 1, 70), c: cos(a), s: sin(a), long, wide: 0.0035 + 0.004 * hash(i, 4, 70) };
});
/** Thumb dents, dragged clay, nicks from the sculpting tool and fine grain. */
const clayHeight = (u, v) => {
  let nick = 0;
  for (const { x, y, c, s, long, wide } of scratches) {
    const dx = ((u - x + 1.5) % 1) - 0.5, dy = ((v - y + 1.5) % 1) - 0.5;
    const along = dx * c + dy * s, across = dx * s - dy * c + 0.012 * sin(along * 40);
    if (abs(along) < long) nick = max(nick, (1 - ease(0, wide, abs(across))) * (1 - ease(0.4, 1, abs(along) / long)));
  }
  return noise(u * 4, v * 4, 1, 4) + noise(u * 9, v * 9, 2, 9) * 0.5 + noise(u * 5, v * 24, 4, 5, 24) * 0.16
    + noise(u * 40, v * 40, 6, 40) * 0.06 + noise(u * 84, v * 84, 7, 84) * 0.03 - nick * 0.3;
};
export const clayBumps = () => relief(256, clayHeight, 0.0085);
/** Faint mottling with a few dark specks, like dust pressed into the clay. */
export const clayTint = () => texture(512, (u, v) => {
  const tone = 0.965 + 0.028 * noise(u * 6, v * 6, 9, 6);
  const speck = dots(u, v, 34, 0.1, 50, 0.2) * ease(-0.2, 0.5, noise(u * 4, v * 4, 12, 4));
  return [tone - speck * 0.4, tone - speck * 0.52, tone - speck * 0.56];
}, THREE.SRGBColorSpace);

// Stockinette: every stitch is a V of two plump strands, and each V nests in the one below it.
export const KNIT = { columns: 8, rows: 16 };
function stitch(u, v) {
  const c = u * KNIT.columns, r = v * KNIT.rows;
  const cx = abs(c - floor(c) - 0.5) - 0.25;
  let best = { height: 0, row: floor(r), along: 0, across: 0 };
  for (let row = floor(r) - 1; row <= floor(r) + 1; row++) {
    const cy = (r - row - 0.5) * 0.68; // a stitch is wider than it is tall
    const along = cx * 0.42 + cy * 0.907, across = cx * 0.907 - cy * 0.42;
    const height = sqrt(max(0, 1 - (across / 0.24) ** 2 - (along / 0.54) ** 2));
    if (height > best.height) best = { height, row, along, across };
  }
  return best;
}
const twist = (s) => sin(s.along * 30 + s.across * 34) * 0.5;
const yarnHeight = (u, v) => {
  const s = stitch(u, v);
  return s.height * 0.8 + twist(s) * 0.07 * s.height + noise(u * 64, v * 64, 3, 64) * 0.035;
};
export const knitBumps = () => relief(512, yarnHeight, 0.028);
export const knitYarn = (stripes) => {
  const colors = stripes.map((hex) => new THREE.Color(hex).convertLinearToSRGB().toArray());
  return texture(512, (u, v) => {
    const s = stitch(u, v);
    const base = colors[((s.row % stripes.length) + stripes.length) % stripes.length];
    const light = 0.34 + 0.6 * ease(0, 0.9, s.height) + 0.05 * twist(s) + 0.05 * noise(u * 90, v * 90, 7, 90);
    return base.map((c) => c * light);
  }, THREE.SRGBColorSpace);
};

// --- GLTFExporter expects a browser canvas and FileReader; these cover the calls it makes ---

const CRC = Array.from({ length: 256 }, (_, n) => {
  for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
  return n >>> 0;
});
function png({ data, width, height }) {
  const row = width * 3, raw = Buffer.alloc((row + 1) * height);
  const rgb = (x, y) => (x < 0 || y < 0 ? 0 : data[(y * width + floor(x / 3)) * 4 + (x % 3)]);
  for (let y = 0; y < height; y++) {
    raw[y * (row + 1)] = 4; // Paeth filter
    for (let x = 0; x < row; x++) {
      const a = rgb(x - 3, y), b = rgb(x, y - 1), c = x < 3 ? 0 : rgb(x - 3, y - 1);
      const p = a + b - c, pa = abs(p - a), pb = abs(p - b), pc = abs(p - c);
      raw[y * (row + 1) + 1 + x] = rgb(x, y) - (pa <= pb && pa <= pc ? a : pb <= pc ? b : c);
    }
  }
  const chunk = (kind, body) => {
    const bytes = Buffer.concat([Buffer.from(kind), body]);
    const end = Buffer.alloc(8 + bytes.length);
    end.writeUInt32BE(body.length, 0);
    bytes.copy(end, 4);
    end.writeUInt32BE((bytes.reduce((h, b) => CRC[(h ^ b) & 255] ^ (h >>> 8), 0xffffffff) ^ 0xffffffff) >>> 0, 4 + bytes.length);
    return end;
  };
  const head = Buffer.alloc(13);
  head.writeUInt32BE(width, 0);
  head.writeUInt32BE(height, 4);
  head.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk("IHDR", head), chunk("IDAT", deflateSync(raw, { level: 9 })), chunk("IEND", Buffer.alloc(0)),
  ]);
}
globalThis.FileReader ??= class {
  readAsArrayBuffer(blob) {
    blob.arrayBuffer().then((buffer) => {
      this.result = buffer;
      this.onloadend?.();
    });
  }
};
globalThis.ImageData ??= class {
  constructor(data, width, height) {
    Object.assign(this, { data, width, height });
  }
};
globalThis.OffscreenCanvas ??= class {
  getContext() {
    return { putImageData: (image) => { this.image = image; } };
  }
  async convertToBlob() {
    return new Blob([png(this.image)], { type: "image/png" });
  }
};
