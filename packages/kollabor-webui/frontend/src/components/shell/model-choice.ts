import type { EngineApi, ModelChoice, Profile, Session } from "@/api";
import { ApiError } from "../../api.ts";
import { providerReady } from "../../provider-readiness.ts";
import { providerProfileLabel } from "../panels/provider-profile-label.ts";
import { startingChoice } from "./starting-choice.ts";

/** Every typed word is part of the row's profile, model or effort: "codex luna max". */
export function matchesChoice(choice: ModelChoice, query: string): boolean {
  // A native row with no level is the model's own default; an ACP one keeps the harness's level.
  const effort = choice.effort || (choice.provider === "acp" ? "" : "default");
  const text = [providerProfileLabel(choice.profile), choice.profile, choice.model, effort].join(" ").toLowerCase();
  return query.toLowerCase().split(/\s+/).every((word) => text.includes(word));
}

/** A pick that did not fully apply. The message says what runs, and ``session`` is that state. */
export class PickError extends Error {
  session?: Session;

  constructor(message: string, session?: Session, options?: ErrorOptions) {
    super(message, options);
    this.session = session;
  }
}

/** What a chat runs, as one comparable value: the three things a pick sets. */
export const runningKey = (session: Pick<Session, "profile" | "model" | "effort">) =>
  [session.profile, session.model, session.effort].map((part) => part ?? "").join("\n");

/** What a chat runs after a pick failed: the engine's read-back when it gave one, else the chat as it was. */
export const stateAfterPick = (reason: unknown, session: Session): Session =>
  reason instanceof PickError && reason.session ? reason.session : session;

const label = (state?: { model?: string; effort?: string }) =>
  [state?.model, state?.effort].filter(Boolean).join(" · ");

/** What a pick is called in a sentence: its model and level, or the profile when it names no model. */
export const pickLabel = (pick: Pick<ModelChoice, "profile" | "model" | "effort">) =>
  [pick.model || pick.profile, pick.effort].filter(Boolean).join(" · ");

/**
 * The picker's label: the model a session runs, its level and its profile. An ACP harness owns its
 * model, so one it has not reported stays unnamed rather than showing the profile's saved one.
 */
export function choiceLabel(
  value: Pick<ModelChoice, "profile" | "model" | "effort">,
  profile?: { model?: string | null; provider?: string | null },
): string[] {
  const model = value.model || (profile?.provider === "acp" ? "" : profile?.model || "");
  return [model || value.profile, value.effort, model ? value.profile : ""];
}

/** A switch whose answer is lost (a 502, a dropped connection) may still have applied: say what runs. */
async function switchProfile(api: EngineApi, ...args: Parameters<EngineApi["setSessionProfile"]>): Promise<Session> {
  try {
    return await api.setSessionProfile(...args);
  } catch (error) {
    const now = await api.getSession(args[0]).catch(() => undefined);
    if (!now) throw error;
    const failed = (error instanceof Error ? error.message : String(error)).replace(/\.?$/, ".");
    throw new PickError(`${failed} It now runs ${[now.profile, label(now)].filter(Boolean).join(" · ")}.`, now, { cause: error });
  }
}

/**
 * Puts a running session on a picked profile, model and effort, for this session only. A native
 * profile takes them as the session's own override; an ACP harness owns its model and effort, so
 * they go to the harness's options, as the Model tab sets them.
 */
export async function applyModelChoice(
  api: EngineApi,
  session: Pick<Session, "session_id" | "profile" | "provider" | "model" | "effort">,
  choice: ModelChoice,
  remember = true, // false for a default or a retry: only a user's own pick is kept for the agent (#2312)
  signal?: AbortSignal, // aborted: no model pick follows the switch
): Promise<Session> {
  if (choice.provider !== "acp") {
    const next = await switchProfile(
      api,
      session.session_id,
      choice.profile,
      choice.model || undefined,
      choice.effort || "", // "" is the model's own default: it clears an earlier pick
      ...(remember ? [] : [false]),
    );
    // The daemon reports the effective state; only attribute a mismatch to an
    // environment variable when the daemon names the variable that supplied it.
    // The same test decides both: a model the pick left empty is not a mismatch.
    const modelMismatch = Boolean(choice.model) && next.model !== choice.model;
    const effortMismatch = (next.effort || "") !== (choice.effort || "");
    if (modelMismatch || effortMismatch) {
      const overrides = [
        modelMismatch ? next.model_override_env : "",
        effortMismatch ? next.effort_override_env : "",
      ].filter((name): name is string => Boolean(name));
      const reason = overrides.length
        ? `${[...new Set(overrides)].join(" and ")} override the selection.`
        : "The provider reported a different effective model or effort.";
      throw new PickError(
        `${choice.profile} kept ${[next.model, next.effort].filter(Boolean).join(" · ")}. ` +
          reason,
        next, // the switch applied: the panel shows what runs
      );
    }
    return next;
  }
  let result_warning: string | undefined; // set by a harness pick that applied but could not be kept
  // The profile the session runs may have been saved as a harness since: under the same name, but not running yet.
  const switched = session.profile !== choice.profile || (session.provider || "acp") !== "acp";
  // The profile switch records the harness's model only through the pick below. With nothing to pick it is the
  // whole choice, so it alone is kept, and only for a user's own pick: a default or a retry never writes (#2312).
  const keepSwitch = remember && !(choice.model || choice.effort);
  if (switched) await switchProfile(api, session.session_id, choice.profile, undefined, undefined, ...(keepSwitch ? [] : [false]));
  if ((choice.model || choice.effort) && !signal?.aborted) {
    // One action: the agent takes the model and level as one change, one change at a time, and puts the
    // model back when it refuses the level, so a pick never half-applies or mixes with one made in
    // another window. It names its profile: the agent refuses it once a switch elsewhere moved the session.
    const pick = { model: choice.model, level: choice.effort, profile: choice.profile, ...(remember ? {} : { _remember: false }) };
    const result: { ok: boolean; message?: string; pick_save_warning?: string } = await api
      .panelAction(session.session_id, "model", "pick", pick)
      .catch((error: unknown) => ({ ok: false, message: error instanceof Error ? error.message : String(error) }));
    result_warning = result.pick_save_warning;
    if (!result.ok) {
      // A request that fails (a 502, a dropped connection) may still have applied, and a switch did.
      const failed = (result.message || `${choice.profile} refused ${label(choice)}`).replace(/\.?$/, ".");
      const now = await api.getSession(session.session_id);
      const runs = [switched ? now.profile : "", label(now)].filter(Boolean).join(" · ");
      throw new PickError(`${failed} It now runs ${runs || "with no model named"}.`, now);
    }
  }
  // The engine reads the harness's options back before an action answers, so the record is what runs,
  // a newer pick made elsewhere meanwhile included.
  const shown = await api.getSession(session.session_id);
  // A pick that applied but could not be kept for a restart travels with the session it describes (#2312).
  return result_warning ? { ...shown, pick_save_warning: result_warning } : shown;
}

/** The agent said no to a switch. One that applied with another model, or whose answer got lost, may be in place. */
function agentRefused(reason: unknown): boolean {
  const answer = reason instanceof PickError ? reason.cause : reason;
  return answer instanceof ApiError && answer.status < 500;
}

/**
 * Moves a chat whose provider could not answer to one that can: its own, if that one was fixed, else what a new
 * session in its folder starts on. The agent decides, by taking the switch or refusing it. Nobody picked this, so it
 * is not kept as the agent's own model (#3353).
 *
 * Its own provider goes without a model: the agent keeps one that was chosen for this chat only, and else takes the
 * one the provider is saved with now.
 */
export async function takeReadyProvider(api: EngineApi, sessionId: string, signal?: AbortSignal): Promise<void> {
  const session = await api.getSession(sessionId);
  if (signal?.aborted) return;
  const { profiles, active, default_loadout } = await api.listProfiles(session.workspace ?? "", session.device ? sessionId : "");
  const named = (name = "") => profiles.find((profile) => profile.name === name);
  const own: ModelChoice = {
    profile: session.profile ?? "", provider: named(session.profile)?.provider ?? session.provider ?? "", model: "", effort: "",
  };
  const start = startingChoice(profiles, active, default_loadout);
  for (const choice of [own, start]) {
    if (!providerReady(named(choice.profile), choice === own ? session.model ?? "" : choice.model)) continue;
    // The person may have picked one meanwhile: the list, and a switch that is refused, take their time.
    if (!sameChoice(await api.getSession(sessionId), session)) return;
    if (signal?.aborted) return; // the message went out without it
    if (!(await applyModelChoice(api, session, choice, false, signal).then(() => false, agentRefused))) return;
  }
}

export const sameChoice = (a: Partial<ModelChoice>, b: Partial<ModelChoice>) =>
  a.profile === b.profile && (a.model || "") === (b.model || "") && (a.effort || "") === (b.effort || "");

/**
 * The picker lists added profiles rather than engine built-ins. Keep the active built-in profile visible so
 * the session can still switch models on the profile it already runs.
 */
export function withoutUnaddedBuiltins(
  rows: ModelChoice[],
  profiles: readonly Profile[],
  running: Pick<ModelChoice, "profile" | "model" | "effort">,
): ModelChoice[] {
  const hidden = new Set(profiles.filter((profile) => profile.is_builtin).map((profile) => profile.name));
  if (!hidden.size) return rows;
  return rows.filter((choice) => !hidden.has(choice.profile) || choice.profile === running.profile);
}
