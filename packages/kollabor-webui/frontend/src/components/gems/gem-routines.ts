/**
 * Routines: many small performances per mode, so a roster of gems resting,
 * thinking or stuck at once never moves in lockstep. A routine rides on top of
 * the activity's own posture, face and props (gem-engine.ts): it adds body
 * moves, may swap the eyes, mouth and gaze, may put the laptop or thought
 * bubble away, and may draw around the gem (`fx`) or in its hands (`held`).
 *
 * The engine picks one at random when a mode starts and another every
 * ROTATE seconds while it lasts (never the same twice running). Routine 0 of
 * every mode is "Classic": the mode exactly as it moved before routines.
 */

import type { Activity } from "./gem-face";
import type { Routine } from "./routines/kit";
import { BUSY_ROUTINES } from "./routines/busy";
import { DONE_ROUTINES } from "./routines/done";
import { DREAMING_ROUTINES } from "./routines/dreaming";
import { READING_ROUTINES } from "./routines/reading";
import { RESTING_ROUTINES } from "./routines/resting";
import { STUCK_ROUTINES } from "./routines/stuck";
import { TALKING_ROUTINES } from "./routines/talking";
import { THINKING_ROUTINES } from "./routines/thinking";

export type RoutineMode = "resting" | "thinking" | "busy" | "reading" | "talking" | "done" | "dreaming" | "stuck";
export const ROUTINE_MODES: readonly RoutineMode[] = [
  "resting", "thinking", "busy", "reading", "talking", "done", "dreaming", "stuck",
];

/** The mode an activity plays. Activities without one (errors, booting, offline, tools in hand) keep their single look. */
export const MODE_OF: Partial<Record<Activity, RoutineMode>> = {
  idle: "resting",
  thinking: "thinking",
  typing: "busy",
  reading: "reading",
  speaking: "talking",
  messaging: "talking",
  dance: "done",
  dreaming: "dreaming",
  waiting: "stuck",
};

/** The activity that shows a mode on its own (Gem Lab). */
export const ACTIVITY_OF: Record<RoutineMode, Activity> = {
  resting: "idle",
  thinking: "thinking",
  busy: "typing",
  reading: "reading",
  talking: "speaking",
  done: "dance",
  dreaming: "dreaming",
  stuck: "waiting",
};

/** Seconds a routine runs before the next is picked, [least, most]. Done plays one routine per celebration. */
export const ROTATE: Record<RoutineMode, readonly [number, number]> = {
  resting: [7, 12],
  thinking: [5, 9],
  busy: [6, 10],
  reading: [6, 10],
  talking: [5, 9],
  done: [Infinity, Infinity],
  dreaming: [9, 15],
  stuck: [6, 10],
};

export type { EyeMix, MouthPose, Routine, RoutineClock, RoutineMoves } from "./routines/kit";

export const ROUTINES: Record<RoutineMode, readonly Routine[]> = {
  resting: RESTING_ROUTINES,
  thinking: THINKING_ROUTINES,
  busy: BUSY_ROUTINES,
  reading: READING_ROUTINES,
  talking: TALKING_ROUTINES,
  done: DONE_ROUTINES,
  dreaming: DREAMING_ROUTINES,
  stuck: STUCK_ROUTINES,
};

/** A random routine of `mode` other than `last` (when there is another). */
export function pickRoutine(mode: RoutineMode, last: number, random = Math.random): number {
  const n = ROUTINES[mode].length;
  if (n <= 1) return 0;
  const pick = Math.floor(random() * (n - 1));
  return last >= 0 && last < n && pick >= last ? pick + 1 : pick;
}

/** Seconds the next routine of `mode` runs. */
export function routineSpan(mode: RoutineMode, random = Math.random): number {
  const [lo, hi] = ROTATE[mode];
  return lo + (hi - lo) * random();
}

