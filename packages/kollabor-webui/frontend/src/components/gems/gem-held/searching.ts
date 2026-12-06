import { BLACK, TAU, WHITE, drawFace, eyeGap, mix, rgba, type FaceFrame } from "../gem-face.ts";
import { facePoint, handAt, summonIn } from "./shared.ts";

/** Magnifier: held visual metadata and its activity-driven painter. */
export const heldMagnifier = {
  id: "searching",
  label: "Magnifier",
  slot: "hands",
  activity: "searching",
  profile: "gem.hand.v1",
  format: "typed",
  fit: { anchor: "gem.face.v1" },
  paint: paintMagnifier,
} as const;

function paintMagnifier(f: FaceFrame) {
  const { ctx, t } = f;
  const { ax, ay, s } = facePoint(f);
  const lx = ax + eyeGap(f) / 2 + (f.still ? 0 : Math.sin(t * 1.6)) * s * 0.045;
  const ly = ay + (f.still ? 0 : Math.sin(t * 2.3)) * s * 0.02;
  const r = s * 0.1;
  ctx.save();
  summonIn(f, lx, ly);
  const hx = lx + r * 0.72;
  const hy = ly + r * 0.72;
  ctx.lineCap = "round";
  ctx.strokeStyle = "#5a3b22";
  ctx.lineWidth = s * 0.034;
  ctx.beginPath();
  ctx.moveTo(hx, hy);
  ctx.lineTo(hx + s * 0.11, hy + s * 0.11);
  ctx.stroke();
  handAt(ctx, hx + s * 0.1, hy + s * 0.1, s, rgba(mix(f.rgb, BLACK, 0.15)), Math.PI / 4);
  // Through the glass: the face beneath, magnified.
  ctx.save();
  ctx.beginPath();
  ctx.arc(lx, ly, r, 0, TAU);
  ctx.clip();
  ctx.fillStyle = rgba(mix(f.rgb, WHITE, 0.4), 0.5);
  ctx.fillRect(lx - r, ly - r, r * 2, r * 2);
  ctx.translate(lx, ly);
  ctx.scale(1.7, 1.7);
  ctx.translate(-lx, -ly);
  drawFace(f);
  ctx.restore();
  ctx.fillStyle = "rgba(255,255,255,0.35)";
  ctx.beginPath();
  ctx.ellipse(lx - r * 0.35, ly - r * 0.4, r * 0.32, r * 0.16, -0.6, 0, TAU);
  ctx.fill();
  ctx.strokeStyle = "#2a2d36";
  ctx.lineWidth = s * 0.022;
  ctx.beginPath();
  ctx.arc(lx, ly, r, 0, TAU);
  ctx.stroke();
  ctx.strokeStyle = "rgba(255,255,255,0.45)";
  ctx.lineWidth = Math.max(0.6, s * 0.006);
  ctx.beginPath();
  ctx.arc(lx, ly, r * 0.9, 1.05 * Math.PI, 1.55 * Math.PI);
  ctx.stroke();
  ctx.restore();
}

/** A Homeworld communicator held to the side of the head, signal pulsing. */
