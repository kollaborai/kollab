import { WHITE, mix, rgba, type FaceFrame } from "../gem-face.ts";
import type { HatDefinition, HatFit } from "./types.ts";

/** Headphones keep their explicit ear anchors instead of using a crown overlay. */
export const headphonesHat: HatDefinition<"headphones"> = {
  id: "headphones",
  label: "Headphones",
  slot: "headwear",
  profile: "gem.crown.v1",
  format: "overlay2d",
  fit: { band: 0.3, fit: 1, rise: 0.06, coat: "perch" },
  paint(frame: FaceFrame, fit: HatFit) {
    const { ctx } = frame;
    const { lx, ly, rx, ry, ty } = fit.ears;
    const width = Math.hypot(rx - lx, ry - ly);
    const cup = width * 0.13;
    ctx.strokeStyle = "#1b1c22";
    ctx.lineWidth = Math.max(1.2, width * 0.06);
    ctx.beginPath();
    ctx.moveTo(lx, ly - cup * 0.9);
    ctx.bezierCurveTo(lx - cup * 0.2, ty - cup * 1.2, rx + cup * 0.2, ty - cup * 1.2, rx, ry - cup * 0.9);
    ctx.stroke();
    for (const [x, y, side] of [[lx, ly, -1], [rx, ry, 1]] as const) {
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(fit.angle);
      ctx.fillStyle = "#16171c";
      ctx.beginPath();
      ctx.roundRect(-cup * 0.55 + side * cup * 0.12, -cup * 0.95, cup * 1.1, cup * 1.9, cup * 0.45);
      ctx.fill();
      ctx.strokeStyle = rgba(mix(frame.rgb, WHITE, 0.4));
      ctx.lineWidth = Math.max(0.8, cup * 0.16);
      ctx.beginPath();
      ctx.roundRect(-cup * 0.38 + side * cup * 0.12, -cup * 0.75, cup * 0.76, cup * 1.5, cup * 0.32);
      ctx.stroke();
      ctx.restore();
    }
  },
};
