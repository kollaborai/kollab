import { BLACK, TAU, WHITE, mix, rgba, type FaceFrame } from "../gem-face.ts";
import { facePoint, handAt, summonIn } from "./shared.ts";

/** Communicator: held visual metadata and its activity-driven painter. */
export const heldCommunicator = {
  id: "messaging",
  label: "Communicator",
  slot: "hands",
  activity: "messaging",
  profile: "gem.hand.v1",
  format: "typed",
  fit: { anchor: "gem.face.v1" },
  paint: paintCommunicator,
} as const;

function paintCommunicator(f: FaceFrame) {
  const { ctx, t } = f;
  const { ax, ay, s } = facePoint(f);
  const dx = ax + s * 0.27;
  const dy = ay + s * 0.03;
  const glow = rgba(mix(f.rgb, WHITE, 0.55));
  ctx.save();
  summonIn(f, dx, dy);
  const base = ctx.globalAlpha;
  if (!f.still) {
    ctx.strokeStyle = glow;
    ctx.lineWidth = Math.max(0.8, s * 0.012);
    for (let i = 0; i < 3; i += 1) {
      const p = (t * 1.1 + i / 3) % 1;
      ctx.globalAlpha = base * (1 - p) * 0.8;
      ctx.beginPath();
      ctx.arc(dx + s * 0.03, dy - s * 0.12, s * (0.03 + p * 0.11), -0.95, 0.05);
      ctx.stroke();
    }
    ctx.globalAlpha = base;
  }
  ctx.translate(dx, dy);
  ctx.rotate(0.2);
  const w = s * 0.085;
  const h = s * 0.16;
  ctx.strokeStyle = "#2a2c36";
  ctx.lineWidth = Math.max(1, s * 0.012);
  ctx.beginPath();
  ctx.moveTo(w * 0.22, -h / 2);
  ctx.lineTo(w * 0.22, -h / 2 - h * 0.32);
  ctx.stroke();
  ctx.fillStyle = f.still || Math.sin(t * 6) > 0 ? "#ff4d6d" : "#5a1a26";
  ctx.beginPath();
  ctx.arc(w * 0.22, -h / 2 - h * 0.34, s * 0.012, 0, TAU);
  ctx.fill();
  const body = ctx.createLinearGradient(-w / 2, 0, w / 2, 0);
  body.addColorStop(0, "#2b2e3a");
  body.addColorStop(1, "#14161d");
  ctx.fillStyle = body;
  ctx.strokeStyle = "rgba(255,255,255,0.25)";
  ctx.lineWidth = Math.max(0.8, s * 0.006);
  ctx.beginPath();
  ctx.roundRect(-w / 2, -h / 2, w, h, w * 0.3);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = glow;
  ctx.beginPath();
  ctx.roundRect(-w * 0.34, -h * 0.38, w * 0.68, h * 0.4, w * 0.12);
  ctx.fill();
  // The Diamond insignia on screen, and the speaker grille.
  ctx.fillStyle = "rgba(10,12,20,0.8)";
  ctx.beginPath();
  ctx.moveTo(0, -h * 0.33);
  ctx.lineTo(w * 0.13, -h * 0.18);
  ctx.lineTo(0, -h * 0.03);
  ctx.lineTo(-w * 0.13, -h * 0.18);
  ctx.closePath();
  ctx.fill();
  ctx.fillStyle = "rgba(255,255,255,0.25)";
  for (let i = 0; i < 3; i += 1) ctx.fillRect(-w * 0.25, h * 0.12 + i * h * 0.08, w * 0.5, h * 0.03);
  handAt(ctx, 0, h * 0.42, s, rgba(mix(f.rgb, BLACK, 0.15)));
  ctx.restore();
}

/** A new task: the Diamond salute, hands meeting over the chest in a diamond. */
