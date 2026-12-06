import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Top: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const topHat: HatDefinition<"top"> = {
  id: "top",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Top Hat",
  fit: { band: 0.125, fit: 0.42, rise: 0.27, coat: "press" },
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
      ctx.fillStyle = "#141418";
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.21 * k, 0.045 * k, 0, 0, TAU);
      ctx.fill();
      ctx.beginPath();
      ctx.roundRect(-0.125 * k, -0.27 * k, 0.25 * k, 0.27 * k, 0.02 * k);
      ctx.fill();
      ctx.fillStyle = rgba(f.rgb);
      ctx.fillRect(-0.125 * k, -0.07 * k, 0.25 * k, 0.05 * k);
      ctx.fillStyle = "rgba(255,255,255,0.12)";
      ctx.fillRect(-0.1 * k, -0.26 * k, 0.04 * k, 0.18 * k);
    ctx.restore();
  },
};
