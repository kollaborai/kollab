import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Hardhat: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const hardhatHat: HatDefinition<"hardhat"> = {
  id: "hardhat",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Hard Hat",
  fit: { band: 0.2, fit: 0.84, rise: 0.17, coat: "press" },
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
      ctx.fillStyle = "#f6c419";
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.2 * k, 0.16 * k, 0, Math.PI, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.26 * k, 0.035 * k, 0, 0, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.strokeStyle = "rgba(0,0,0,0.25)";
      ctx.beginPath();
      ctx.moveTo(0, -0.16 * k);
      ctx.lineTo(0, -0.02 * k);
      ctx.stroke();
    ctx.restore();
  },
};
