import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Party: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const partyHat: HatDefinition<"party"> = {
  id: "party",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Party",
  fit: { band: 0.15, fit: 0.36, rise: 0.41, coat: "press" },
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
      ctx.moveTo(-0.15 * k, 0);
      ctx.lineTo(0, -0.36 * k);
      ctx.lineTo(0.15 * k, 0);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.save();
      ctx.clip();
      ctx.strokeStyle = "rgba(255,255,255,0.75)";
      ctx.lineWidth = 0.035 * k;
      for (let i = 0; i < 4; i += 1) {
        ctx.beginPath();
        ctx.moveTo(-0.2 * k, -i * 0.1 * k);
        ctx.lineTo(0.2 * k, -i * 0.1 * k - 0.1 * k);
        ctx.stroke();
      }
      ctx.restore();
      ctx.fillStyle = "#fff6c9";
      ctx.beginPath();
      ctx.arc(0, -0.37 * k, 0.045 * k, 0, TAU);
      ctx.fill();
    ctx.restore();
  },
};
