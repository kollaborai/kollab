import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Aviator: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const aviatorHat: HatDefinition<"aviator"> = {
  id: "aviator",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Aviator",
  fit: { band: 0.2, fit: 0.8, rise: 0.19, coat: "perch" },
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
      ctx.fillStyle = "#87512e"; ctx.beginPath(); ctx.ellipse(0, 0, 0.2 * k, 0.17 * k, 0, Math.PI, TAU); ctx.lineTo(0.2 * k, 0.06 * k); ctx.lineTo(0.12 * k, 0.06 * k); ctx.lineTo(0.12 * k, 0); ctx.lineTo(-0.12 * k, 0); ctx.lineTo(-0.12 * k, 0.06 * k); ctx.lineTo(-0.2 * k, 0.06 * k); ctx.closePath(); ctx.fill(); ctx.stroke();
      for (const x of [-0.085, 0.085]) { ctx.fillStyle = "#a9dce6"; ctx.strokeStyle = "#d8b878"; ctx.lineWidth = Math.max(0.8, 0.024 * k); ctx.beginPath(); ctx.arc(x * k, -0.085 * k, 0.06 * k, 0, TAU); ctx.fill(); ctx.stroke(); }
    ctx.restore();
  },
};
