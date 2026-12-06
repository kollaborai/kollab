import { BLACK, WHITE, mix, rgba, type FaceFrame } from "../gem-face.ts";
import { facePoint, handAt } from "./shared.ts";

/** Task Salute: held visual metadata and its activity-driven painter. */
export const heldSalute = {
  id: "task-salute",
  label: "Task Salute",
  slot: "hands",
  activity: "tasking",
  profile: "gem.hand.v1",
  format: "typed",
  fit: { anchor: "gem.face.v1" },
  paint: paintSalute,
} as const;

function paintSalute(f: FaceFrame) {
  const { ctx } = f;
  const { ax, ay, s } = facePoint(f);
  const cx = ax - s * 0.03;
  const cy = ay + s * 0.24;
  const p = f.still ? 1 : Math.min(1, f.since / 0.3);
  const r = s * 0.06;
  ctx.save();
  ctx.globalAlpha *= p;
  ctx.strokeStyle = rgba(mix(f.rgb, WHITE, 0.6));
  ctx.lineWidth = Math.max(1, s * 0.014);
  ctx.beginPath();
  ctx.moveTo(cx, cy - r);
  ctx.lineTo(cx + r * 0.8, cy);
  ctx.lineTo(cx, cy + r);
  ctx.lineTo(cx - r * 0.8, cy);
  ctx.closePath();
  ctx.stroke();
  for (const side of [-1, 1]) {
    handAt(ctx, cx + side * (r * 0.8 + s * 0.03 + (1 - p) * s * 0.12), cy, s, rgba(mix(f.rgb, BLACK, 0.15)), side * 0.6);
  }
  ctx.restore();
}

/** The task's checklist, ticked off item by item, then a fresh page. */
