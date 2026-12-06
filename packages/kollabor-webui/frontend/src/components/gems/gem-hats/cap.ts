import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Cap: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const capHat: HatDefinition<"cap"> = {
  id: "cap",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Cap",
  fit: { band: 0.18, fit: 0.8, rise: 0.15, coat: "press" },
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
      ctx.fillStyle = accent;
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.18 * k, 0.14 * k, 0, Math.PI, TAU);
      ctx.fill();
      ctx.beginPath();
      ctx.ellipse(0.17 * k, -0.005 * k, 0.15 * k, 0.035 * k, 0.08, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "rgba(0,0,0,0.25)";
      ctx.beginPath();
      ctx.arc(0, -0.14 * k, 0.022 * k, 0, TAU);
      ctx.fill();
    ctx.restore();
  },
};
