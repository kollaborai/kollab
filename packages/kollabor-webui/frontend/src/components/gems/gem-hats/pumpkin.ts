import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Pumpkin: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const pumpkinHat: HatDefinition<"pumpkin"> = {
  id: "pumpkin",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Pumpkin",
  fit: { band: 0.17, fit: 0.4, rise: 0.26, coat: "press" },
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
      ctx.fillStyle = "#e8741c";
      for (const x of [-0.09, 0.09, 0]) {
        ctx.beginPath();
        ctx.ellipse(x * k, -0.1 * k, 0.085 * k, 0.1 * k, 0, 0, TAU);
        ctx.fill();
        ctx.stroke();
      }
      ctx.fillStyle = "rgba(255,255,255,0.22)";
      ctx.beginPath();
      ctx.ellipse(-0.02 * k, -0.15 * k, 0.02 * k, 0.04 * k, 0, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "#3f7a2a";
      ctx.beginPath();
      ctx.roundRect(-0.015 * k, -0.25 * k, 0.03 * k, 0.07 * k, 0.01 * k);
      ctx.fill();
      ctx.strokeStyle = "#3f7a2a";
      ctx.lineWidth = Math.max(0.8, 0.012 * k);
      ctx.beginPath();
      ctx.moveTo(0.01 * k, -0.22 * k);
      ctx.bezierCurveTo(0.08 * k, -0.3 * k, 0.12 * k, -0.18 * k, 0.07 * k, -0.2 * k);
      ctx.stroke();
    ctx.restore();
  },
};
