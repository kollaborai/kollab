import { BLACK, mix, rgba, type FaceFrame } from "../gem-face.ts";
import { facePoint, handAt, summonIn } from "./shared.ts";

/** Checklist: held visual metadata and its activity-driven painter. */
export const heldClipboard = {
  id: "task-clipboard",
  label: "Checklist",
  slot: "hands",
  activity: "tasking",
  profile: "gem.hand.v1",
  format: "typed",
  fit: { anchor: "gem.face.v1" },
  paint: paintClipboard,
} as const;

function paintClipboard(f: FaceFrame) {
  const { ctx } = f;
  const { ax, ay, s } = facePoint(f);
  const cx = ax - s * 0.03;
  const cy = ay + s * 0.3;
  const w = s * 0.3;
  const h = s * 0.32;
  ctx.save();
  summonIn(f, cx, cy, 1.3);
  ctx.translate(cx, cy);
  ctx.rotate(-0.08);
  ctx.fillStyle = "#a8743f";
  ctx.strokeStyle = "rgba(0,0,0,0.35)";
  ctx.lineWidth = Math.max(0.8, s * 0.006);
  ctx.beginPath();
  ctx.roundRect(-w / 2, -h / 2, w, h, s * 0.02);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#fbfaf5";
  ctx.beginPath();
  ctx.roundRect(-w / 2 + s * 0.02, -h / 2 + s * 0.035, w - s * 0.04, h - s * 0.05, s * 0.008);
  ctx.fill();
  ctx.fillStyle = "#c9ccd4";
  ctx.beginPath();
  ctx.roundRect(-w * 0.18, -h / 2 - s * 0.015, w * 0.36, s * 0.042, s * 0.012);
  ctx.fill();
  ctx.stroke();
  const done = f.still ? 2 : Math.floor(((f.since - 1.3) * 0.7) % 4);
  for (let row = 0; row < 3; row += 1) {
    const y = -h / 2 + s * 0.09 + row * s * 0.075;
    const bx = -w / 2 + s * 0.045;
    ctx.strokeStyle = "#6b7080";
    ctx.lineWidth = Math.max(0.7, s * 0.007);
    ctx.strokeRect(bx, y - s * 0.017, s * 0.034, s * 0.034);
    ctx.fillStyle = row < done ? "#b9bec9" : "#8e94a3";
    ctx.fillRect(bx + s * 0.055, y - s * 0.006, w * (row === 1 ? 0.42 : 0.52), s * 0.012);
    if (row < done) {
      ctx.strokeStyle = "#2fb36b";
      ctx.lineWidth = Math.max(1, s * 0.014);
      ctx.beginPath();
      ctx.moveTo(bx + s * 0.006, y);
      ctx.lineTo(bx + s * 0.015, y + s * 0.011);
      ctx.lineTo(bx + s * 0.034, y - s * 0.016);
      ctx.stroke();
    }
  }
  for (const side of [-1, 1]) handAt(ctx, side * w * 0.5, h * 0.1, s, rgba(mix(f.rgb, BLACK, 0.15)), side * 0.4);
  ctx.restore();
}

/**
 * Side-on at a laptop, like Schroeder at his piano: the gem has turned to face
 * right and scooted left, and the laptop sits in front of it with its screen
 * toward the gem. Not drawn with the body, so it stays put while the gem
 * bounces with the typing. `desk` slides it in as the gem turns.
 */
