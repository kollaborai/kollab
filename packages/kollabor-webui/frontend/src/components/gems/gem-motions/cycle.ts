import type { GemMotionVariant } from "./types.ts";

export const cycle: GemMotionVariant = {
  id: "cycle",
  label: "Cycle",
  slot: "body-motion",
  profile: "gem.motion.v1",
  format: "procedural",
  fit: { renderer: "shared-gem-body", activityAware: true },
  paint: (frame) => {
    if (frame.still || frame.activity !== "idle") return;
    if (frame.t > frame.strollAt && (frame.near || frame.t > frame.strollAt + 3)) {
      const nextAt = frame.t + 14 + 10 * frame.random();
      const crystal = frame.home[frame.shapeOf("crystal")] > 0.5;
      const options = [frame.shapeOf("dome"), frame.shapeOf("cloud"), frame.shapeOf(crystal ? "brilliant" : "crystal")];
      frame.setStroll(nextAt, options[Math.floor(frame.random() * options.length)]);
    }
    if (frame.t >= frame.strollAt) frame.pull(frame.stroll, 0.7);
  },
};
