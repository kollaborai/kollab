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
import { ERROR_ROUTINES } from "./routines/error";
import { READING_ROUTINES } from "./routines/reading";
import { RESTING_ROUTINES } from "./routines/resting";
import { STUCK_ROUTINES } from "./routines/stuck";
import { TALKING_ROUTINES } from "./routines/talking";
import { THINKING_ROUTINES } from "./routines/thinking";

export type RoutineMode = "resting" | "thinking" | "busy" | "reading" | "talking" | "done" | "dreaming" | "stuck" | "error";
export const ROUTINE_MODES: readonly RoutineMode[] = [
  "resting", "thinking", "busy", "reading", "talking", "done", "dreaming", "stuck", "error",
];

/** The mode an activity plays. Activities without one (booting, offline, tools in hand) keep their single look. */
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
  error: "error",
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
  error: "error",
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
  error: [5, 9],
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
  error: ERROR_ROUTINES,
};

/**
 * A random routine of `mode` other than `last` (when there is another), each
 * as likely as its weight. `handsFull` skips the routines that draw hands;
 * Classic draws none, so it is always left.
 */
export function pickRoutine(mode: RoutineMode, last: number, random = Math.random, handsFull = false): number {
  const list = ROUTINES[mode];
  const weights = list.map((r, i) => ((i === last && list.length > 1) || (handsFull && r.hands) ? 0 : Math.max(0, r.weight ?? 1)));
  let roll = random() * weights.reduce((a, b) => a + b, 0);
  for (let i = 0; i < list.length; i += 1) {
    roll -= weights[i];
    if (roll < 0) return i;
  }
  return 0; // float rounding at the very top of the roll
}

/** A gem's place in its routines: which one plays, since when, until when, and the last one each mode showed. */
export type Rotation = { mode: RoutineMode | null; index: number; since: number; until: number; last?: Partial<Record<RoutineMode, number>> };

/**
 * Moves `rt` on to time `t`: a new mode picks a routine, the one playing holds
 * for its span, then another takes over; done plays one per celebration
 * (`start` is when the celebration began). A gem with its hands full drops a
 * routine that draws hands. `pin` keeps one routine. True when it picked.
 */
export function rotate(
  rt: Rotation,
  mode: RoutineMode,
  t: number,
  start: number,
  { pin = null, handsFull = false, random = Math.random }: { pin?: number | null; handsFull?: boolean; random?: () => number } = {},
): boolean {
  const crowded = handsFull && rt.mode === mode && ROUTINES[mode][rt.index]?.hands;
  const due = rt.mode !== mode || (mode === "done" ? Math.abs(rt.since - start) > 0.05 : pin == null && (t >= rt.until || !!crowded));
  if (!due) return false;
  // Coming back to a mode (a second celebration, resting again after work) never replays the routine it showed last.
  const last = (rt.last ??= {});
  rt.index = pin ?? pickRoutine(mode, last[mode] ?? (rt.mode === mode ? rt.index : -1), random, handsFull);
  last[mode] = rt.index;
  rt.mode = mode;
  rt.since = start;
  rt.until = t + routineSpan(mode, random, rt.index);
  return true;
}

/**
 * True on a frame that shows the gem's plain look: no routine, or Classic
 * (routine 0) once the body has blended in from the last one (`blend` seconds).
 * A saved headshot is taken only then, never mid-routine with a yo-yo or a mug.
 */
export function plainLook(rt: Rotation, t: number, blend: number): boolean {
  return rt.mode === null || (rt.index === 0 && t - rt.since >= blend);
}

/** Seconds the next routine of `mode` runs: the mode's ROTATE, or longer when routine `index` needs it. */
export function routineSpan(mode: RoutineMode, random = Math.random, index = -1): number {
  const [lo, hi] = ROTATE[mode];
  // lo === hi covers done's [Infinity, Infinity]: Infinity - Infinity is NaN.
  return Math.max(lo === hi ? lo : lo + (hi - lo) * random(), ROUTINES[mode][index]?.span ?? 0);
}
