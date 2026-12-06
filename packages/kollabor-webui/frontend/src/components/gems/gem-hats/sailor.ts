import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Sailor: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const sailorHat: HatDefinition<"sailor"> = {
  id: "sailor",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Sailor",
  fit: { band: 0.18, fit: 0.65, rise: 0.18, coat: "perch" },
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
      ctx.fillStyle = "#f7f4e8";
      ctx.beginPath();
      ctx.moveTo(-0.18 * k, 0); ctx.lineTo(-0.14 * k, -0.15 * k);
      ctx.quadraticCurveTo(0, -0.2 * k, 0.14 * k, -0.15 * k);
      ctx.lineTo(0.18 * k, 0); ctx.closePath(); ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#244773"; ctx.fillRect(-0.18 * k, -0.045 * k, 0.36 * k, 0.045 * k);
    ctx.restore();
  },
};
