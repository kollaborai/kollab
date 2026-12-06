import type { GemMotionVariant } from "./types.ts";

export const jelly: GemMotionVariant = {
  id: "jelly",
  label: "Jelly",
  slot: "body-motion",
  profile: "gem.motion.v1",
  format: "procedural",
  fit: { renderer: "shared-gem-body", activityAware: true },
  paint: (frame) => {
    if (frame.still) return;
    const e = Math.min(1, frame.stir);
    frame.pull(frame.shapeOf("dome"), e * 0.3);
    frame.pull(frame.shapeOf("cloud"), e * 0.2);
  },
};
