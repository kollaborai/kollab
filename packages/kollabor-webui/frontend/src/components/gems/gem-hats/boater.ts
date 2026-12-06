import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Boater: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const boaterHat: HatDefinition<"boater"> = {
  id: "boater",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Boater",
  fit: { band: 0.17, fit: 0.55, rise: 0.16, coat: "perch" },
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
      ctx.fillStyle = "#e9cd82"; ctx.beginPath(); ctx.ellipse(0, 0, 0.25 * k, 0.04 * k, 0, 0, TAU); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.roundRect(-0.17 * k, -0.16 * k, 0.34 * k, 0.16 * k, 0.02 * k); ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#aa3541"; ctx.fillRect(-0.17 * k, -0.055 * k, 0.34 * k, 0.05 * k);
    ctx.restore();
  },
};
