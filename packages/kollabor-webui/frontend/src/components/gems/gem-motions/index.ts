import { mood } from "./mood.ts";
import { jelly } from "./jelly.ts";
import { cycle } from "./cycle.ts";
import type { GemMotionVariant } from "./types.ts";

export const GEM_MOTION_MODULES: Readonly<Record<GemMotionVariant["id"], GemMotionVariant>> = { mood, jelly, cycle };
