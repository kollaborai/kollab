import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Flower: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const flowerHat: HatDefinition<"flower"> = {
  id: "flower",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Flower",
  fit: { band: 0.14, fit: 0.5, rise: 0.28, coat: "perch" },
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
      ctx.fillStyle = "#e86592";
      for (let i = 0; i < 5; i += 1) { const a = i * TAU / 5; ctx.beginPath(); ctx.ellipse(Math.sin(a) * 0.09 * k, (-0.14 + Math.cos(a) * 0.09) * k, 0.065 * k, 0.085 * k, -a, 0, TAU); ctx.fill(); ctx.stroke(); }
      ctx.fillStyle = "#ffd657"; ctx.beginPath(); ctx.arc(0, -0.14 * k, 0.055 * k, 0, TAU); ctx.fill();
    ctx.restore();
  },
};
