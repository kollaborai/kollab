import { ApiError, type ModelChoice, type Session } from "@/api";

/**
 * What a session starts on, and what a failed pick does on Try Again (#2312, #957). Kept apart from App so the
 * rules can be exercised without mounting it.
 */

/**
 * What a session starting in `folder` runs on. New Session uses the form's pick (the folder's default shown, or a
 * model picked by hand), else that folder's default loadout. An offline agent's Start is not the form's: a model
 * picked there is for New Session, never for another agent, so it takes the folder's default.
 */
export async function resolveStartChoice(input: {
  shown: ModelChoice;
  folder: string;
  startedFor: string | null | undefined;
  pickedByHand: boolean;
  forOfflineAgent: boolean;
  folderDefault: () => Promise<ModelChoice>;
}): Promise<ModelChoice> {
  const { shown, folder, startedFor, pickedByHand, forOfflineAgent, folderDefault } = input;
  if (!forOfflineAgent && pickedByHand) return shown;
  if (folder === (startedFor ?? "") && !(forOfflineAgent && pickedByHand)) return shown;
  // This folder's answer is still on its way (or never came): ask now, so a session never starts on another
  // folder's default.
  try {
    return await folderDefault();
  } catch {
    // An offline agent never runs another agent's hand pick: with no default to read it starts on the profile's own.
    return forOfflineAgent ? { profile: "", provider: "", model: "", effort: "" } : shown;
  }
}

/** The pick that rides on the create request, so no turn precedes it. Only a hand pick is kept as the agent's own. */
export const createRequestPick = (start: ModelChoice, keptByHand: boolean) => ({
  model: start.model || undefined,
  effort: start.effort || undefined,
  remember: keptByHand || undefined,
});

/** A start that carried a pick is read back by the engine; one it did not read back is applied afterwards. */
export const needsFallbackApply = (start: ModelChoice, session: Pick<Session, "pick_restore">) =>
  Boolean((start.model || start.effort) && !session.pick_restore);

/**
 * The notice for a pick the daemon did not take, or null. Try Again re-applies it. It keeps the pick only if the
 * user chose it by hand: a saved pick is already the agent's own, and a default is never kept.
 */
export function pickNotTaken(
  session: Pick<Session, "pick_restore" | "profile" | "provider" | "model" | "effort">,
  keptByHand: boolean,
): { pick: ModelChoice; reason: string; remember: boolean } | null {
  const lost = session.pick_restore;
  if (!lost?.error) return null;
  return {
    // A store that could not be read names no pick: Try Again then re-applies what the chat runs.
    pick: lost.profile
      ? { profile: lost.profile, provider: session.provider ?? "", model: lost.model, effort: lost.effort }
      : { profile: session.profile ?? "default", provider: session.provider ?? "", model: session.model ?? "", effort: session.effort ?? "" },
    reason: lost.error,
    remember: keptByHand,
  };
}

/** The engine's mark on a failed create: its launch carried the chosen pick, failed, and left no session running. */
const pickRefused = (reason: unknown) =>
  reason instanceof ApiError && (reason.body as { pick_refused?: unknown } | null)?.pick_refused === true;

/**
 * Starts a session with its chosen model riding on the create request. If the engine says that launch failed on
 * the pick (a model or level the profile cannot launch with; it stopped the daemon and kept no session), the agent
 * is started once more on the profile's own, and `pickError` says why, so the user gets a chat and a notice with
 * Try Again instead of nothing. Any other failure is raised as it was and never retried: a lost response or a
 * server error may have left an agent running, and a second create would duplicate or hide it. A saved-pick
 * restore is never retried either: it refuses on purpose rather than run a default.
 */
export async function createWithPick(
  create: (body: Record<string, unknown>) => Promise<Session>,
  body: Record<string, unknown>,
): Promise<{ session: Session; pickError?: string }> {
  const carriesPick = Boolean(body.model || body.effort) && !body.restore_pick;
  try {
    return { session: await create(body) };
  } catch (reason) {
    if (!carriesPick || !pickRefused(reason)) throw reason;
    const { model: _model, effort: _effort, remember: _remember, ...plain } = body;
    const session = await create(plain);
    return { session, pickError: (reason as Error).message };
  }
}
