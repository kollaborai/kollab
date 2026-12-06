import type { GemMotionVariant } from "./types.ts";

export const mood: GemMotionVariant = {
  id: "mood",
  label: "Mood",
  slot: "body-motion",
  profile: "gem.motion.v1",
  format: "procedural",
  fit: { renderer: "shared-gem-body", activityAware: true },
  paint: () => {},
};
