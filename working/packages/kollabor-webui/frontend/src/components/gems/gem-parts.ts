import { resolveActivity } from "@/components/mascots/activity";
import type { Activity } from "./gem-face";
import { contactShadow, type HatFit } from "./gem-hats";

/** One filled shape of an installed hat, in hat units: x across the band, y up from it (negative is up). */
export type OverlayPrimitive =
  | { shape: "ellipse"; cx: number; cy: number; rx: number; ry: number; fill: string }
  | { shape: "roundedRect"; x: number; y: number; width: number; height: number; radius: number; fill: string }
  | { shape: "polygon"; points: readonly (readonly [number, number])[]; fill: string };

/** An installed gem hat (profile gem.crown.v1): data only, drawn at the crown like a built-in hat. */
export type GemCrownPart = {
  schemaVersion: 1;
  kind: "part";
  id: string;
  label: string;
  slot: "headwear";
  profile: "gem.crown.v1";
  visual: {
    format: "overlay2d";
    /** Its band width, how far down the head it sits, its height, and whether it presses a coat flat. */
    fit: { band: number; fit: number; rise: number; coat: "perch" | "press" };
    poses: Partial<Record<Activity | "working" | "default", readonly OverlayPrimitive[]>>;
  };
};

const ACTIVITIES = new Set<string>([
  "idle", "thinking", "reading", "typing", "speaking", "searching", "messaging", "tasking",
  "error", "waiting", "dreaming", "dance", "booting", "offline", "working",
]);
const HEX = /^#(?:[\da-f]{6}|[\da-f]{8})$/i;

function within(value: unknown, low: number, high: number): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= low && value <= high;
}

/** A size: above zero and at most `high`, as the engine's catalog checks it. */
function size(value: unknown, high: number): value is number {
  return within(value, 0, high) && value > 0;
}

function validPrimitive(value: unknown): value is OverlayPrimitive {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const p = value as Record<string, unknown>;
  if (typeof p.fill !== "string" || !HEX.test(p.fill)) return false;
  if (p.shape === "ellipse") return within(p.cx, -2, 2) && within(p.cy, -2, 2) && size(p.rx, 2) && size(p.ry, 2);
  if (p.shape === "roundedRect") {
    return within(p.x, -2, 2) && within(p.y, -2, 2) && size(p.width, 2) && size(p.height, 2) && within(p.radius, 0, 2);
  }
  return p.shape === "polygon" && Array.isArray(p.points) && p.points.length >= 3 && p.points.length <= 32
    && p.points.every((point) => Array.isArray(point) && point.length === 2 && point.every((v) => within(v, -2, 2)));
}

/** The engine validated the package; this keeps bad geometry out of the canvas all the same. */
export function isGemCrownPart(value: unknown): value is GemCrownPart {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const part = value as Record<string, unknown>;
  const visual = part.visual as Record<string, unknown> | null | undefined;
  const fit = visual?.fit as Record<string, unknown> | null | undefined;
  const poses = visual?.poses as Record<string, unknown> | null | undefined;
  if (part.schemaVersion !== 1 || part.kind !== "part" || typeof part.id !== "string" || typeof part.label !== "string"
    || part.slot !== "headwear" || part.profile !== "gem.crown.v1" || visual?.format !== "overlay2d") return false;
  if (!fit || !size(fit.band, 1) || !size(fit.fit, 1) || !size(fit.rise, 1)
    || (fit.coat !== "perch" && fit.coat !== "press")) return false;
  if (!poses || typeof poses !== "object" || Array.isArray(poses)) return false;
  const entries = Object.entries(poses);
  return entries.length > 0 && entries.every(([name, shapes]) => (name === "default" || ACTIVITIES.has(name))
    && Array.isArray(shapes) && shapes.length <= 64 && shapes.every(validPrimitive));
}

/** Draw an installed hat where gem-engine fitted it, with the band shadow a built-in hat casts. */
export function drawGemCrownPart(ctx: CanvasRenderingContext2D, part: GemCrownPart, activity: Activity, fit: HatFit): void {
  // Like a character: the exact activity, else working for the working ones, else idle, else the default pose.
  const pose = resolveActivity(part.visual.poses, activity);
  const shapes = (pose ? part.visual.poses[pose as keyof typeof part.visual.poses] : undefined) ?? part.visual.poses.default;
  // A band near zero scales the hat to Infinity; the canvas throws on that and would stop the gem's frame.
  if (!shapes || ![fit.x, fit.y, fit.angle, fit.squash, fit.k].every(Number.isFinite)) return;
  const k = fit.k;
  ctx.save();
  ctx.translate(fit.x, fit.y);
  ctx.rotate(fit.angle);
  ctx.scale(1, fit.squash);
  contactShadow(ctx, k, part.visual.fit.band * 1.05);
  ctx.scale(k, k);
  for (const shape of shapes) {
    ctx.fillStyle = shape.fill;
    ctx.beginPath();
    if (shape.shape === "ellipse") ctx.ellipse(shape.cx, shape.cy, shape.rx, shape.ry, 0, 0, Math.PI * 2);
    else if (shape.shape === "roundedRect") ctx.roundRect(shape.x, shape.y, shape.width, shape.height, shape.radius);
    else {
      shape.points.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.closePath();
    }
    ctx.fill();
  }
  ctx.restore();
}
