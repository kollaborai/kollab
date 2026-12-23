import type { UpdateCheckResponse } from "./api";

export type UpdateNoticeInput = {
  /** The status of the newest result, or null before any result (or after the notice was closed). */
  status: UpdateCheckResponse["status"] | null;
  releaseVersion: string | null;
  /** The release the user closed the notice for, kept on this computer. */
  dismissedVersion: string | null;
  /** The release the user chose to be reminded about later; hidden until the engine's time passes. */
  snoozedVersion: string | null;
  /** The end of the snooze, in epoch seconds. */
  snoozedUntil: number | null;
  /** A manual Check Again asked for the newest result. */
  checkRequested: boolean;
  /** A manual Check Again is running now. */
  checking: boolean;
};

/**
 * Whether the update notice shows.
 *
 * A closed release never shows. A release put off for later stays hidden on a page load until its
 * time passes. A page load shows an available release and nothing else, so a current or failed
 * result is quiet. A manual Check Again shows whatever it returns, so the button always has a visible answer.
 */
export function shouldShowUpdateNotice(input: UpdateNoticeInput): boolean {
  if (input.checking) return true;
  const available = input.status === "available" && input.releaseVersion !== null;
  if (available && input.releaseVersion === input.dismissedVersion) return false;
  if (input.checkRequested) return input.status !== null;
  if (available && input.releaseVersion === input.snoozedVersion
    && input.snoozedUntil !== null && input.snoozedUntil > Date.now() / 1000) return false;
  return available;
}
