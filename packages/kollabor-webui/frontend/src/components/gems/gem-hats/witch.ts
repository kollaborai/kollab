import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Witch: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const witchHat: HatDefinition<"witch"> = {
  id: "witch",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Witch",
  fit: { band: 0.15, fit: 0.4, rise: 0.5, coat: "press" },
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
      ctx.fillStyle = "#1d1630";
      ctx.strokeStyle = "rgba(170,140,230,0.55)";
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.28 * k, 0.05 * k, 0, 0, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(-0.15 * k, -0.01 * k);
      ctx.quadraticCurveTo(-0.08 * k, -0.25 * k, 0.02 * k, -0.42 * k);
      ctx.quadraticCurveTo(0.12 * k, -0.5 * k, 0.2 * k, -0.44 * k);
      ctx.quadraticCurveTo(0.08 * k, -0.36 * k, 0.07 * k, -0.24 * k);
      ctx.quadraticCurveTo(0.1 * k, -0.1 * k, 0.15 * k, -0.01 * k);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#e8742a";
      ctx.beginPath();
      ctx.moveTo(-0.15 * k, -0.01 * k);
      ctx.lineTo(0.15 * k, -0.01 * k);
      ctx.lineTo(0.135 * k, -0.065 * k);
      ctx.lineTo(-0.13 * k, -0.065 * k);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "#f6d24a";
      ctx.lineWidth = Math.max(0.8, 0.015 * k);
      ctx.strokeRect(-0.03 * k, -0.06 * k, 0.06 * k, 0.045 * k);
    ctx.restore();
  },
};
