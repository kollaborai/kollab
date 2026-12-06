import { TAU, type FaceFrame } from "../gem-face.ts";

export function handAt(ctx: CanvasRenderingContext2D, x: number, y: number, s: number, color: string, angle = 0) {
  ctx.fillStyle = color;
  ctx.strokeStyle = "rgba(0,0,0,0.35)";
  ctx.lineWidth = Math.max(0.8, s * 0.006);
  ctx.beginPath();
  ctx.ellipse(x, y, s * 0.042, s * 0.027, angle, 0, TAU);
  ctx.fill();
  ctx.stroke();
}

/**
 * Grow a summoned tool in around (x, y) over its first moments, or shrink it
 * back into the gem as it is put away (`f.leave`).
 */
export function summonIn(f: FaceFrame, x: number, y: number, start = 0) {
  const p = f.leave !== undefined ? 1 - f.leave : f.still ? 1 : Math.min(1, Math.max(0, (f.since - start) / 0.35));
  const e = 1 - (1 - p) ** 3;
  const k = 0.4 + 0.6 * e;
  f.ctx.globalAlpha *= e;
  f.ctx.translate(x, y);
  f.ctx.scale(k, k);
  f.ctx.translate(-x, -y);
}

export function facePoint(f: FaceFrame) {
  const s = f.box.s;
  return { ax: f.box.x + f.anchor.x * s + f.shift.x, ay: f.box.y + f.anchor.y * s + f.shift.y, s };
}
