import type { Activity, FaceFrame } from "./gem-face.ts";
import { COAT_KNOBS, type CoatKnobs } from "./gem-face.ts";
import { coatCrown, coatPress } from "./gem-fur.ts";
import { GEM_COATS, type CoatStyle } from "./gem-coats/index.ts";

export type OverlayPrimitive =
  | { shape: "ellipse"; cx: number; cy: number; rx: number; ry: number; fill: string }
  | { shape: "roundedRect"; x: number; y: number; width: number; height: number; radius: number; fill: string }
  | { shape: "polygon"; points: readonly (readonly [number, number])[]; fill: string };

export type GemOverlayPart = {
  schemaVersion: 1;
  kind: "part";
  id: string;
  label: string;
  slot: "face" | "eyes" | "headwear" | "eyewear";
  profile: "gem.face.v1" | "gem.crown.v1";
  visual: {
    format: "overlay2d";
    fit?: { band: number; fit: number; rise: number; coat: "perch" | "press" };
    poses: Partial<Record<Activity | "default", readonly OverlayPrimitive[]>>;
  };
};

export type GemCoatPart = {
  schemaVersion: 1;
  kind: "part";
  id: string;
  label: string;
  slot: "hair" | "fur";
  profile: "gem.coat.v1";
  visual: { format: "coat"; preset: string; overrides?: Partial<CoatKnobs> };
};

export type GemOverlayProjection = { x: number; y: number; angle: number; scale: number; squash?: number };

const ACTIVITY_NAMES = new Set<Activity>([
  "idle", "thinking", "reading", "typing", "speaking", "searching", "messaging", "tasking",
  "error", "waiting", "dreaming", "dance", "booting", "offline",
]);
const HEX = /^#(?:[\da-f]{6}|[\da-f]{8})$/i;

function finiteIn(value: unknown, low: number, high: number): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= low && value <= high;
}

function validPrimitive(value: unknown): value is OverlayPrimitive {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const p = value as Record<string, unknown>;
  if (typeof p.fill !== "string" || !HEX.test(p.fill)) return false;
  if (p.shape === "ellipse") return [p.cx, p.cy].every((v) => finiteIn(v, -2, 2)) && finiteIn(p.rx, 0.0001, 2) && finiteIn(p.ry, 0.0001, 2);
  if (p.shape === "roundedRect") {
    return finiteIn(p.x, -2, 2) && finiteIn(p.y, -2, 2) && finiteIn(p.width, 0.0001, 2) &&
      finiteIn(p.height, 0.0001, 2) && finiteIn(p.radius, 0, 2);
  }
  return p.shape === "polygon" && Array.isArray(p.points) && p.points.length >= 3 && p.points.length <= 32 &&
    p.points.every((point) => Array.isArray(point) && point.length === 2 && point.every((v) => finiteIn(v, -2, 2)));
}

/** Frontend guard for data already validated by the engine; rejects unsafe geometry before canvas work. */
export function validateGemOverlayPart(value: unknown): value is GemOverlayPart {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const part = value as Record<string, unknown>;
  if (part.schemaVersion !== 1 || part.kind !== "part" || typeof part.id !== "string" ||
    typeof part.label !== "string" || !part.label.length || part.label.length > 80 ||
    !["face", "eyes", "headwear", "eyewear"].includes(String(part.slot)) ||
    !["gem.face.v1", "gem.crown.v1"].includes(String(part.profile)) ||
    (part.slot === "headwear") !== (part.profile === "gem.crown.v1")) return false;
  const visual = part.visual as Record<string, unknown> | null;
  if (!visual || visual.format !== "overlay2d") return false;
  if (part.slot === "headwear") {
    const fit = visual.fit as Record<string, unknown> | null;
    if (!fit || !finiteIn(fit.band, 0.0001, 1) || !finiteIn(fit.fit, 0.0001, 1) ||
      !finiteIn(fit.rise, 0.0001, 1) || !["perch", "press"].includes(String(fit.coat))) return false;
  }
  const poses = visual.poses as Record<string, unknown> | null;
  if (!poses || typeof poses !== "object" || Array.isArray(poses)) return false;
  const entries = Object.entries(poses);
  return entries.length > 0 && entries.every(([name, primitives]) =>
    (name === "default" || ACTIVITY_NAMES.has(name as Activity)) && Array.isArray(primitives) &&
    primitives.length <= 64 && primitives.every(validPrimitive));
}

/** Draw a validated, data-only part in the host box. The box clip is the final bounds guard. */
export function drawGemOverlayPart(
  context: CanvasRenderingContext2D,
  part: GemOverlayPart,
  frame: FaceFrame,
  projection: GemOverlayProjection,
) {
  if (!validateGemOverlayPart(part)) return false;
  const primitives = part.visual.poses[frame.activity] ?? part.visual.poses.default;
  if (!primitives) return false;
  const { box } = frame;
  context.save();
  context.beginPath();
  context.rect(0, 0, context.canvas.width, context.canvas.height);
  context.clip();
  context.translate(projection.x, projection.y);
  context.rotate(projection.angle);
  context.scale(projection.scale, projection.scale * (projection.squash ?? 1));
  if (part.slot !== "headwear") {
    context.translate(box.x, box.y);
    context.scale(box.s, box.s);
  }
  for (const primitive of primitives) {
    context.fillStyle = primitive.fill;
    context.beginPath();
    if (primitive.shape === "ellipse") {
      context.ellipse(primitive.cx, primitive.cy, primitive.rx, primitive.ry, 0, 0, Math.PI * 2);
    } else if (primitive.shape === "roundedRect") {
      context.roundRect(primitive.x, primitive.y, primitive.width, primitive.height, primitive.radius);
    } else {
      primitive.points.forEach(([x, y], i) => i ? context.lineTo(x, y) : context.moveTo(x, y));
      context.closePath();
    }
    context.fill();
  }
  context.restore();
  return true;
}

/** Keep a custom coat on the existing gem shader and its established knob ranges. */
export function resolveGemCoatPart(part: GemCoatPart) {
  if (part.schemaVersion !== 1 || part.kind !== "part" || part.profile !== "gem.coat.v1" || part.visual.format !== "coat") return null;
  const kind = part.slot;
  const definition = GEM_COATS[`${kind}.${part.visual.preset}` as keyof typeof GEM_COATS];
  if (!definition || definition.slot !== kind) return null;
  const base = definition.style;
  const overrides = part.visual.overrides ?? {};
  if (Object.keys(overrides).some((key) => !COAT_KNOBS.some((knob) => knob.key === key))) return null;
  const style = { ...base } as CoatStyle;
  for (const [key, value] of Object.entries(overrides)) {
    const knob = COAT_KNOBS.find((candidate) => candidate.key === key);
    if (!knob || !finiteIn(value, knob.min, knob.max)) return null;
    (style as unknown as Record<string, number>)[key] = value;
  }
  return { kind, style, definition };
}

export function gemCoatFit(style: CoatStyle) {
  return { crown: coatCrown(style), press: coatPress(style) };
}
