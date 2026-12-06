import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Halo: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const haloHat: HatDefinition<"halo"> = {
  id: "halo",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Halo",
  fit: { band: 0.14, fit: 0.5, rise: 0.21, coat: "perch" },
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
      ctx.strokeStyle = "#e5a824"; ctx.lineWidth = Math.max(1.2, 0.04 * k); ctx.beginPath(); ctx.ellipse(0, -0.14 * k, 0.19 * k, 0.055 * k, 0, 0, TAU); ctx.stroke();
      ctx.strokeStyle = "#fff3ae"; ctx.lineWidth = Math.max(0.6, 0.012 * k); ctx.stroke();
    ctx.restore();
  },
};
