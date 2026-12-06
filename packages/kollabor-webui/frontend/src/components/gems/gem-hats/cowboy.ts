import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Cowboy: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const cowboyHat: HatDefinition<"cowboy"> = {
  id: "cowboy",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Cowboy",
  fit: { band: 0.17, fit: 0.55, rise: 0.21, coat: "perch" },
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
      ctx.fillStyle = "#b77a3f"; ctx.strokeStyle = "#714321";
      ctx.beginPath(); ctx.moveTo(-0.16 * k, 0); ctx.lineTo(-0.13 * k, -0.17 * k);
      ctx.quadraticCurveTo(-0.07 * k, -0.23 * k, 0, -0.16 * k);
      ctx.quadraticCurveTo(0.07 * k, -0.23 * k, 0.13 * k, -0.17 * k);
      ctx.lineTo(0.16 * k, 0); ctx.closePath(); ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#704222"; ctx.fillRect(-0.15 * k, -0.055 * k, 0.3 * k, 0.045 * k);
      ctx.fillStyle = "#b77a3f"; ctx.beginPath(); ctx.moveTo(-0.29 * k, -0.055 * k);
      ctx.quadraticCurveTo(-0.24 * k, 0.09 * k, 0, 0.035 * k);
      ctx.quadraticCurveTo(0.24 * k, 0.09 * k, 0.29 * k, -0.055 * k);
      ctx.quadraticCurveTo(0, 0.02 * k, -0.29 * k, -0.055 * k); ctx.fill(); ctx.stroke();
    ctx.restore();
  },
};
