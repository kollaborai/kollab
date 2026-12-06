import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Graduate: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const graduateHat: HatDefinition<"graduate"> = {
  id: "graduate",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Graduate",
  fit: { band: 0.15, fit: 0.5, rise: 0.18, coat: "perch" },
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
      ctx.fillStyle = "#303549"; ctx.beginPath(); ctx.moveTo(-0.13 * k, 0); ctx.lineTo(-0.13 * k, -0.1 * k);
      ctx.lineTo(0.13 * k, -0.1 * k); ctx.lineTo(0.13 * k, 0); ctx.closePath(); ctx.fill();
      ctx.beginPath(); ctx.moveTo(-0.27 * k, -0.13 * k); ctx.lineTo(0, -0.21 * k); ctx.lineTo(0.27 * k, -0.13 * k); ctx.lineTo(0, -0.055 * k); ctx.closePath(); ctx.fill(); ctx.stroke();
      ctx.strokeStyle = "#f3c84b"; ctx.lineWidth = Math.max(0.8, 0.018 * k); ctx.beginPath(); ctx.moveTo(0, -0.13 * k); ctx.lineTo(0.22 * k, -0.14 * k); ctx.lineTo(0.22 * k, -0.025 * k); ctx.stroke();
    ctx.restore();
  },
};
