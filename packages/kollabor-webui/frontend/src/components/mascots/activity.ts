import type { MascotActivity, MascotMappedActivity } from "./types";

export const WORKING_ACTIVITIES = new Set<MascotActivity>(["typing", "reading", "searching", "messaging", "tasking"]);

/** Resolve an authored state without hiding unsupported states from the app. */
export function resolveActivity(
  activities: Partial<Record<MascotMappedActivity, unknown>>,
  activity: MascotActivity,
): MascotActivity | "working" | null {
  if (activities[activity] !== undefined) return activity;
  if (WORKING_ACTIVITIES.has(activity) && activities.working !== undefined) return "working";
  if (activity !== "offline" && activities.idle !== undefined) return "idle";
  return null;
}

export function activityElapsed(startedAt: number, now: number): number {
  return Math.max(0, (now - startedAt) / 1000);
}
