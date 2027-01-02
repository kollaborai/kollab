import { ApiError, type Session } from "../../api.ts";

export type OfflineWakeTarget = {
  identity: string;
  workspace: string;
  conversationId?: string;
};

export type OfflineWakeRowState =
  | { phase: "starting" | "checking" }
  | { phase: "error" | "uncertain"; error: string };

export type OfflineWakeOutcome<T> =
  | { status: "started"; session: T; recovered: boolean }
  | { status: "failed"; stage: "preflight" | "create"; error: unknown }
  | { status: "uncertain"; error?: unknown };

export type OfflineWakeTimeouts = {
  preflightMs: number;
  createMs: number;
  applyMs: number;
  listMs: number;
  reconcileDelaysMs: number[];
};

export const OFFLINE_WAKE_TIMEOUTS: OfflineWakeTimeouts = {
  preflightMs: 12_000,
  createMs: 30_000,
  applyMs: 15_000,
  listMs: 3_000,
  reconcileDelaysMs: [0, 500, 1_000, 2_000, 3_000],
};

type OfflineSession = Pick<Session, "session_id" | "identity" | "workspace" | "conversation_id" | "device">;

type StartOfflineWakeInput<T extends OfflineSession, Choice> = {
  target: OfflineWakeTarget;
  /** False after an uncertain result; that click may reconcile, but must not POST again. */
  allowCreate: boolean;
  preflight: (signal: AbortSignal) => Promise<Choice>;
  create: (choice: Choice, signal: AbortSignal, target: OfflineWakeTarget) => Promise<T>;
  listSessions: (signal: AbortSignal) => Promise<readonly T[]>;
  onPhase?: (phase: "starting" | "checking") => void;
  timeouts?: Partial<OfflineWakeTimeouts>;
  wait?: (milliseconds: number) => Promise<void>;
};

export function offlineWakeKey(target: Pick<OfflineWakeTarget, "identity" | "workspace">): string {
  return JSON.stringify([target.identity, target.workspace]);
}

export function claimOfflineWake(inFlight: Set<string>, key: string): boolean {
  if (inFlight.has(key)) return false;
  inFlight.add(key);
  return true;
}

export function releaseOfflineWake(inFlight: Set<string>, key: string): void {
  inFlight.delete(key);
}

export function offlineWakePresentation(state?: OfflineWakeRowState): {
  opening: boolean;
  error: string | undefined;
} {
  return {
    opening: state?.phase === "starting" || state?.phase === "checking",
    error: state?.phase === "error" || state?.phase === "uncertain" ? state.error : undefined,
  };
}

/** A target must identify one local session unambiguously before a lost create is adopted. */
export function matchingOfflineSession<T extends OfflineSession>(
  sessions: readonly T[],
  target: OfflineWakeTarget,
): T | undefined {
  const matches = sessions.filter((session) =>
    !session.device &&
    session.identity === target.identity &&
    (session.workspace || "") === target.workspace &&
    (!target.conversationId || session.conversation_id === target.conversationId),
  );
  return matches.length === 1 ? matches[0] : undefined;
}

class OfflineWakeDeadlineError extends Error {
  constructor(stage: string, timeoutMs: number) {
    super(`${stage} did not finish within ${timeoutMs} ms.`);
    this.name = "OfflineWakeDeadlineError";
  }
}

async function withDeadline<T>(
  stage: string,
  timeoutMs: number,
  operation: (signal: AbortSignal) => Promise<T>,
): Promise<T> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const expired = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(new OfflineWakeDeadlineError(stage, timeoutMs));
    }, timeoutMs);
  });
  try {
    return await Promise.race([
      Promise.resolve().then(() => operation(controller.signal)),
      expired,
    ]);
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

export function withOfflineWakeDeadline<T>(
  stage: string,
  timeoutMs: number,
  operation: (signal: AbortSignal) => Promise<T>,
): Promise<T> {
  return withDeadline(stage, timeoutMs, operation);
}

function provesNoSessionWasCreated(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;
  const body = error.body as { pick_refused?: unknown } | null;
  if (body?.pick_refused === true) return true;
  // These responses reject the request before the route can start a session. A conflict,
  // timeout, rate limit, or server error may follow work already accepted by the engine.
  return [400, 401, 403, 404, 422].includes(error.status);
}

const sleep = (milliseconds: number) => new Promise<void>((resolve) => setTimeout(resolve, milliseconds));

async function reconcile<T extends OfflineSession, Choice>(
  input: StartOfflineWakeInput<T, Choice>,
  timeouts: OfflineWakeTimeouts,
  wait: (milliseconds: number) => Promise<void>,
  previousError?: unknown,
): Promise<OfflineWakeOutcome<T>> {
  input.onPhase?.("checking");
  let lastError = previousError;
  for (const delay of timeouts.reconcileDelaysMs) {
    if (delay > 0) await wait(delay);
    try {
      const sessions = await withDeadline("session reconciliation", timeouts.listMs, input.listSessions);
      const session = matchingOfflineSession(sessions, input.target);
      if (session) return { status: "started", session, recovered: true };
    } catch (error) {
      lastError = error;
    }
  }
  return { status: "uncertain", error: lastError };
}

/** Starts once, then reconciles an ambiguous POST; retry-only calls never issue another POST. */
export async function startOfflineWake<T extends OfflineSession, Choice>(
  input: StartOfflineWakeInput<T, Choice>,
): Promise<OfflineWakeOutcome<T>> {
  const timeouts = { ...OFFLINE_WAKE_TIMEOUTS, ...input.timeouts };
  const wait = input.wait ?? sleep;
  if (!input.allowCreate) return reconcile(input, timeouts, wait);

  input.onPhase?.("starting");
  let choice: Choice;
  try {
    choice = await withDeadline("offline agent profile preflight", timeouts.preflightMs, input.preflight);
  } catch (error) {
    return { status: "failed", stage: "preflight", error };
  }

  try {
    const session = await withDeadline(
      "offline agent session start",
      timeouts.createMs,
      (signal) => input.create(choice, signal, input.target),
    );
    return { status: "started", session, recovered: false };
  } catch (error) {
    if (provesNoSessionWasCreated(error)) return { status: "failed", stage: "create", error };
    return reconcile(input, timeouts, wait, error);
  }
}

/** Publish a created/recovered session before starting noncritical background refreshes. */
export function publishOfflineSession<T extends Pick<Session, "session_id">>(
  session: T,
  target: OfflineWakeTarget,
  effects: {
    invalidate: () => void;
    upsert: (session: T) => void;
    removeOffline: (target: OfflineWakeTarget) => void;
    activate: (sessionId: string) => void;
    refreshSessions: () => Promise<unknown> | void;
    refreshAgentPool: () => Promise<unknown> | void;
  },
): void {
  effects.invalidate();
  effects.upsert(session);
  effects.removeOffline(target);
  effects.activate(session.session_id);
  void Promise.resolve().then(effects.refreshSessions).catch(() => undefined);
  void Promise.resolve().then(effects.refreshAgentPool).catch(() => undefined);
}
