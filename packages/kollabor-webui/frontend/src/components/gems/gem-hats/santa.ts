import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Santa: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const santaHat: HatDefinition<"santa"> = {
  id: "santa",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Santa",
  fit: { band: 0.19, fit: 0.78, rise: 0.34, coat: "press" },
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
      ctx.fillStyle = "#d42a36";
      ctx.beginPath();
      ctx.moveTo(-0.17 * k, -0.02 * k);
      ctx.quadraticCurveTo(-0.08 * k, -0.34 * k, 0.12 * k, -0.3 * k);
      ctx.quadraticCurveTo(0.24 * k, -0.27 * k, 0.26 * k, -0.12 * k);
      ctx.quadraticCurveTo(0.14 * k, -0.18 * k, 0.17 * k, -0.02 * k);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#f7f4ef";
      ctx.beginPath();
      ctx.roundRect(-0.2 * k, -0.06 * k, 0.4 * k, 0.08 * k, 0.04 * k);
      ctx.fill();
      ctx.beginPath();
      ctx.arc(0.26 * k, -0.1 * k, 0.045 * k, 0, TAU);
      ctx.fill();
    ctx.restore();
  },
};
