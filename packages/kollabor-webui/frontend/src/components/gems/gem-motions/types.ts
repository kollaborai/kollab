import type { Activity } from "../gem-face.ts";

export type MotionFrame = {
  activity: Activity;
  still: boolean;
  t: number;
  near: boolean;
  stir: number;
  home: readonly number[];
  goal: number[];
  shapeOf: (shape: "brilliant" | "crystal" | "dome" | "cloud") => number;
  pull: (shape: number, amount: number) => void;
  strollAt: number;
  stroll: number;
  setStroll: (at: number, shape: number) => void;
  random: () => number;
};

export type GemMotionVariant = {
  id: "mood" | "jelly" | "cycle";
  label: string;
  slot: "body-motion";
  profile: "gem.motion.v1";
  format: "procedural";
  fit: { renderer: "shared-gem-body"; activityAware: true };
  paint: (frame: MotionFrame) => void;
};
