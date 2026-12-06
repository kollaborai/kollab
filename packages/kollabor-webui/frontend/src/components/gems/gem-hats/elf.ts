import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Elf: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const elfHat: HatDefinition<"elf"> = {
  id: "elf",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Elf",
  fit: { band: 0.17, fit: 0.6, rise: 0.44, coat: "press" },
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
      ctx.fillStyle = "#1f9a4a";
      ctx.beginPath();
      ctx.moveTo(-0.16 * k, -0.02 * k);
      ctx.quadraticCurveTo(-0.02 * k, -0.2 * k, 0.05 * k, -0.42 * k);
      ctx.quadraticCurveTo(0.1 * k, -0.2 * k, 0.16 * k, -0.02 * k);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#d42a36";
      ctx.beginPath();
      ctx.roundRect(-0.18 * k, -0.06 * k, 0.36 * k, 0.065 * k, 0.03 * k);
      ctx.fill();
      ctx.fillStyle = "#f2c94c";
      ctx.beginPath();
      ctx.arc(0.05 * k, -0.43 * k, 0.03 * k, 0, TAU);
      ctx.fill();
    ctx.restore();
  },
};
