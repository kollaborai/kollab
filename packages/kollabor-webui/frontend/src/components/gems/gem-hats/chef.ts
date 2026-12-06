import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Chef: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const chefHat: HatDefinition<"chef"> = {
  id: "chef",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Chef",
  fit: { band: 0.16, fit: 0.55, rise: 0.27, coat: "perch" },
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
      ctx.fillStyle = "#faf8ef";
      ctx.beginPath(); ctx.roundRect(-0.15 * k, -0.13 * k, 0.3 * k, 0.14 * k, 0.02 * k); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(-0.14 * k, -0.10 * k);
      ctx.bezierCurveTo(-0.27 * k, -0.15 * k, -0.19 * k, -0.27 * k, -0.08 * k, -0.22 * k);
      ctx.bezierCurveTo(-0.04 * k, -0.32 * k, 0.07 * k, -0.32 * k, 0.09 * k, -0.22 * k);
      ctx.bezierCurveTo(0.2 * k, -0.27 * k, 0.27 * k, -0.15 * k, 0.14 * k, -0.10 * k);
      ctx.closePath(); ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#e4e0d7"; ctx.fillRect(-0.15 * k, -0.045 * k, 0.3 * k, 0.045 * k);
    ctx.restore();
  },
};
