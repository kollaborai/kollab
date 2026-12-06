import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Horns: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const hornsHat: HatDefinition<"horns"> = {
  id: "horns",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Horns",
  fit: { band: 0.15, fit: 0.56, rise: 0.21, coat: "perch" },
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
      ctx.fillStyle = "#d3263a";
      for (const side of [-1, 1]) {
        ctx.beginPath();
        ctx.moveTo(side * 0.06 * k, 0.02 * k);
        ctx.quadraticCurveTo(side * 0.07 * k, -0.12 * k, side * 0.17 * k, -0.2 * k);
        ctx.quadraticCurveTo(side * 0.14 * k, -0.08 * k, side * 0.15 * k, 0.03 * k);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }
    ctx.restore();
  },
};
