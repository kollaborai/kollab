import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Beret: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const beretHat: HatDefinition<"beret"> = {
  id: "beret",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Beret",
  fit: { band: 0.21, fit: 0.74, rise: 0.12, coat: "press" },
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
      ctx.fillStyle = "#b3202a";
      ctx.beginPath();
      ctx.ellipse(-0.03 * k, -0.04 * k, 0.22 * k, 0.075 * k, -0.15, 0, TAU);
      ctx.fill();
      ctx.beginPath();
      ctx.arc(-0.03 * k, -0.12 * k, 0.018 * k, 0, TAU);
      ctx.fill();
    ctx.restore();
  },
};
