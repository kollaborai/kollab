import { TAU, WHITE, hue, mix, rgba, star, type FaceFrame } from "../gem-face.ts";
import type { HatFit, HatDefinition } from "./types.ts";

/** Propeller: fit and paint travel together so catalogs cannot drift from the host adapter. */
export const propellerHat: HatDefinition<"propeller"> = {
  id: "propeller",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  label: "Propeller",
  fit: { band: 0.19, fit: 0.72, rise: 0.24, coat: "perch" },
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
      ctx.fillStyle = "#e94f46"; ctx.beginPath(); ctx.ellipse(0, 0, 0.19 * k, 0.15 * k, 0, Math.PI, TAU); ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#f4c43e"; ctx.beginPath(); ctx.moveTo(0, -0.15 * k); ctx.lineTo(0, 0); ctx.lineTo(0.19 * k, 0); ctx.quadraticCurveTo(0.18 * k, -0.15 * k, 0, -0.15 * k); ctx.fill();
      ctx.strokeStyle = "#424451"; ctx.lineWidth = Math.max(0.8, 0.018 * k); ctx.beginPath(); ctx.moveTo(0, -0.14 * k); ctx.lineTo(0, -0.22 * k); ctx.stroke();
      ctx.fillStyle = "#4db2df"; ctx.beginPath(); ctx.ellipse(0, -0.23 * k, 0.18 * k, 0.035 * k, -0.12, 0, TAU); ctx.fill(); ctx.stroke();
    ctx.restore();
  },
};
