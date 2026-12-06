import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Beanie: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const beanieHat: HatDefinition<"beanie"> = {
  id: "beanie",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Beanie",
  fit: { band: 0.21, fit: 0.84, rise: 0.25, coat: "press" },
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
      ctx.fillStyle = `hsl(${(hue(f.rgb) + 30) % 360}, 62%, 50%)`;
      ctx.beginPath();
      ctx.ellipse(0, -0.02 * k, 0.19 * k, 0.18 * k, 0, Math.PI, TAU);
      ctx.fill();
      ctx.fillStyle = `hsl(${(hue(f.rgb) + 30) % 360}, 62%, 40%)`;
      ctx.beginPath();
      ctx.roundRect(-0.21 * k, -0.06 * k, 0.42 * k, 0.08 * k, 0.03 * k);
      ctx.fill();
      ctx.strokeStyle = "rgba(255,255,255,0.18)";
      for (let i = -4; i <= 4; i += 1) {
        ctx.beginPath();
        ctx.moveTo(i * 0.045 * k, -0.055 * k);
        ctx.lineTo(i * 0.045 * k, 0.015 * k);
        ctx.stroke();
      }
      ctx.fillStyle = "#f4f1ea";
      ctx.beginPath();
      ctx.arc(0, -0.22 * k, 0.05 * k, 0, TAU);
      ctx.fill();
    ctx.restore();
  },
};
