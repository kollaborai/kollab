import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Bucket: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const bucketHat: HatDefinition<"bucket"> = {
  id: "bucket",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Bucket",
  fit: { band: 0.19, fit: 0.72, rise: 0.18, coat: "perch" },
  paint(f: FaceFrame, fit: HatFit) {
    const { ctx } = f;
    const k = fit.k;
    const accent = `hsl(${(hue(f.rgb) + 150) % 360}, 82%, 58%)`;
    ctx.save();
    ctx.translate(fit.x, fit.y);
    ctx.rotate(fit.angle);
    ctx.scale(1, fit.squash);
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.lineWidth = Math.max(0.8, k * 0.012);
    ctx.strokeStyle = "rgba(0,0,0,0.35)";
      ctx.fillStyle = "#598b74"; ctx.beginPath();
      ctx.moveTo(-0.25 * k, 0); ctx.lineTo(-0.17 * k, -0.17 * k);
      ctx.quadraticCurveTo(0, -0.2 * k, 0.17 * k, -0.17 * k);
      ctx.lineTo(0.25 * k, 0); ctx.quadraticCurveTo(0, 0.05 * k, -0.25 * k, 0); ctx.fill(); ctx.stroke();
      ctx.strokeStyle = "rgba(255,255,255,0.4)"; ctx.beginPath(); ctx.moveTo(-0.18 * k, -0.055 * k); ctx.lineTo(0.18 * k, -0.055 * k); ctx.stroke();
    ctx.restore();
  },
};
