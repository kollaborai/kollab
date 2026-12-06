import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Crown: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const crownHat: HatDefinition<"crown"> = {
  id: "crown",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Crown",
  fit: { band: 0.19, fit: 0.46, rise: 0.24, coat: "perch" },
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
      const gold = ctx.createLinearGradient(0, -0.22 * k, 0, 0);
      gold.addColorStop(0, "#fff1a8");
      gold.addColorStop(1, "#d39b12");
      ctx.fillStyle = gold;
      ctx.strokeStyle = "#8a6400";
      ctx.beginPath();
      ctx.moveTo(-0.18 * k, 0);
      ctx.lineTo(-0.2 * k, -0.2 * k);
      ctx.lineTo(-0.09 * k, -0.1 * k);
      ctx.lineTo(0, -0.24 * k);
      ctx.lineTo(0.09 * k, -0.1 * k);
      ctx.lineTo(0.2 * k, -0.2 * k);
      ctx.lineTo(0.18 * k, 0);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      for (const [color, x] of [["#e0303c", -0.1], [rgba(f.rgb), 0], ["#2f6fe0", 0.1]] as const) {
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(x * k, -0.045 * k, 0.026 * k, 0, TAU);
        ctx.fill();
      }
    ctx.restore();
  },
};
