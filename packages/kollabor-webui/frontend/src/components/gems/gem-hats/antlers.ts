import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Antlers: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const antlersHat: HatDefinition<"antlers"> = {
  id: "antlers",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Antlers",
  fit: { band: 0.14, fit: 0.56, rise: 0.31, coat: "perch" },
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
      ctx.strokeStyle = "#7a4a26";
      ctx.lineWidth = 0.035 * k;
      for (const side of [-1, 1]) {
        ctx.beginPath();
        ctx.moveTo(side * 0.08 * k, 0);
        ctx.quadraticCurveTo(side * 0.1 * k, -0.15 * k, side * 0.2 * k, -0.28 * k);
        ctx.moveTo(side * 0.11 * k, -0.12 * k);
        ctx.lineTo(side * 0.2 * k, -0.15 * k);
        ctx.moveTo(side * 0.15 * k, -0.2 * k);
        ctx.lineTo(side * 0.13 * k, -0.3 * k);
        ctx.stroke();
      }
    ctx.restore();
  },
};
