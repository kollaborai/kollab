import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Wizard: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const wizardHat: HatDefinition<"wizard"> = {
  id: "wizard",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Wizard",
  fit: { band: 0.17, fit: 0.42, rise: 0.48, coat: "press" },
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
      ctx.fillStyle = "#4a2a8f";
      ctx.beginPath();
      ctx.moveTo(-0.17 * k, 0);
      ctx.quadraticCurveTo(-0.02 * k, -0.3 * k, 0.12 * k, -0.48 * k);
      ctx.quadraticCurveTo(0.06 * k, -0.24 * k, 0.17 * k, 0);
      ctx.closePath();
      ctx.fill();
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.25 * k, 0.045 * k, 0, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "#ffd84d";
      for (const [x, y, r] of [[-0.04, -0.12, 0.03], [0.05, -0.26, 0.022], [-0.08, -0.04, 0.018]]) {
        star(ctx, x * k, y * k, r * k);
      }
    ctx.restore();
  },
};
