import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../src/api.ts";
import {
  claimOfflineWake,
  offlineWakeKey,
  offlineWakePresentation,
  publishOfflineSession,
  releaseOfflineWake,
  startOfflineWake,
  type OfflineWakeTarget,
} from "../src/components/shell/offline-wake.ts";
import { createSessionRefreshGate } from "../src/utils/session-refresh.ts";

const target: OfflineWakeTarget = {
  identity: "lapis",
  workspace: "/work/project",
  conversationId: "conversation-7",
};

const restoredSession = {
  session_id: "session-7",
  identity: target.identity,
  workspace: target.workspace,
  conversation_id: target.conversationId,
};

const noDelays = { preflightMs: 10, createMs: 10, listMs: 10, reconcileDelaysMs: [0] };

function startOptions(overrides: Partial<Parameters<typeof startOfflineWake>[0]> = {}) {
  return {
    target,
    allowCreate: true,
    preflight: async () => ({ profile: "default" }),
    create: async () => restoredSession,
    listSessions: async () => [],
    wait: async () => {},
    timeouts: noDelays,
    ...overrides,
  };
}

describe("issue #4003 offline wake state", () => {
  it("keys duplicate protection by identity and workspace, and releases it after a start", () => {
    const inFlight = new Set<string>();
    const sameAgentElsewhere = { ...target, workspace: "/work/other" };
    const key = offlineWakeKey(target);

    expect(offlineWakeKey(sameAgentElsewhere)).not.toBe(key);
    expect(claimOfflineWake(inFlight, key)).toBe(true);
    expect(claimOfflineWake(inFlight, key)).toBe(false);
    expect(claimOfflineWake(inFlight, offlineWakeKey(sameAgentElsewhere))).toBe(true);

    releaseOfflineWake(inFlight, key);
    expect(claimOfflineWake(inFlight, key)).toBe(true);
  });

  it("maps in-flight and uncertain outcomes to an opening row or actionable error", () => {
    expect(offlineWakePresentation({ phase: "starting" })).toEqual({
      opening: true,
      error: undefined,
    });
    expect(offlineWakePresentation({ phase: "checking" })).toEqual({
      opening: true,
      error: undefined,
    });
    expect(offlineWakePresentation({
      phase: "uncertain",
      error: "Couldn't confirm startup. Check again before starting another session.",
    })).toEqual({
      opening: false,
      error: "Couldn't confirm startup. Check again before starting another session.",
    });
  });

  it("bounds a hung profile preflight and does not send the create request", async () => {
    vi.useFakeTimers();
    try {
      const create = vi.fn(async () => restoredSession);
      const pending = startOfflineWake(startOptions({
        preflight: () => new Promise(() => {}),
        create,
        timeouts: { ...noDelays, preflightMs: 25 },
      }));

      await vi.advanceTimersByTimeAsync(25);
      const result = await pending;

      expect(result).toMatchObject({ status: "failed", stage: "preflight" });
      expect(create).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("aborts a timed-out create and reconciles instead of issuing another POST", async () => {
    vi.useFakeTimers();
    try {
      let createSignal: AbortSignal | undefined;
      const create = vi.fn((_choice: { profile: string }, signal: AbortSignal) => {
        createSignal = signal;
        return new Promise<typeof restoredSession>(() => {});
      });
      const listSessions = vi.fn(async () => []);
      const pending = startOfflineWake(startOptions({
        create,
        listSessions,
        timeouts: { ...noDelays, createMs: 25, reconcileDelaysMs: [0] },
      }));
      await vi.advanceTimersByTimeAsync(25);
      const result = await pending;
      expect(result.status).toBe("uncertain");
      expect(createSignal?.aborted).toBe(true);
      expect(create).toHaveBeenCalledTimes(1);
      expect(listSessions).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("bounds a hung reconciliation snapshot without creating during a check-only retry", async () => {
    vi.useFakeTimers();
    try {
      const create = vi.fn(async () => restoredSession);
      const listSessions = vi.fn(() => new Promise<never>(() => {}));
      const pending = startOfflineWake(startOptions({
        allowCreate: false,
        create,
        listSessions,
        timeouts: { ...noDelays, listMs: 25, reconcileDelaysMs: [0] },
      }));
      await vi.advanceTimersByTimeAsync(25);
      const result = await pending;
      expect(result.status).toBe("uncertain");
      expect(create).not.toHaveBeenCalled();
      expect(listSessions).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });


  it("reconciles a lost create response and retains the target conversation without a second POST", async () => {
    let listCalls = 0;
    const create = vi.fn(async (_choice, _signal, requestedTarget) => {
      expect(requestedTarget.conversationId).toBe(target.conversationId);
      throw new TypeError("connection closed after the request was sent");
    });
    const listSessions = vi.fn(async () => {
      listCalls += 1;
      return listCalls === 1 ? [] : [restoredSession];
    });

    const result = await startOfflineWake(startOptions({
      create,
      listSessions,
      timeouts: { ...noDelays, reconcileDelaysMs: [0, 0] },
    }));

    expect(result).toMatchObject({ status: "started", recovered: true, session: restoredSession });
    expect(create).toHaveBeenCalledTimes(1);
    expect(listSessions).toHaveBeenCalledTimes(2);
  });

  it("does not adopt an ambiguous session match after a lost response", async () => {
    const create = vi.fn(async () => {
      throw new TypeError("connection closed after the request was sent");
    });
    const listSessions = vi.fn(async () => [
      restoredSession,
      { ...restoredSession, session_id: "session-8" },
    ]);

    const result = await startOfflineWake(startOptions({
      create,
      listSessions,
      timeouts: { ...noDelays, reconcileDelaysMs: [0, 0] },
    }));

    expect(result.status).toBe("uncertain");
    expect(create).toHaveBeenCalledTimes(1);
    expect(listSessions).toHaveBeenCalledTimes(2);
  });


  it("keeps an unresolved create indeterminate and a later check never sends another POST", async () => {
    const create = vi.fn(async () => {
      throw new TypeError("connection closed after the request was sent");
    });
    const listSessions = vi.fn(async () => []);

    const first = await startOfflineWake(startOptions({ create, listSessions }));
    const checkedAgain = await startOfflineWake(startOptions({
      allowCreate: false,
      preflight: vi.fn(async () => ({ profile: "must-not-run" })),
      create,
      listSessions,
    }));

    expect(first.status).toBe("uncertain");
    expect(checkedAgain.status).toBe("uncertain");
    expect(create).toHaveBeenCalledTimes(1);
  });

  it("treats explicit pick refusal as a no-session result, preserving safe retry semantics", async () => {
    const refused = new ApiError("pick refused", 503, { pick_refused: true });
    const create = vi.fn(async () => {
      throw refused;
    });
    const listSessions = vi.fn(async () => []);

    const result = await startOfflineWake(startOptions({ create, listSessions }));

    expect(result).toMatchObject({ status: "failed", stage: "create", error: refused });
    expect(listSessions).not.toHaveBeenCalled();
  });

  it("invalidates pre-create lists and activates before noncritical refreshes resolve", async () => {
    const gate = createSessionRefreshGate();
    const oldList = gate.startList();
    const calls: string[] = [];
    let finishRefresh!: () => void;
    const pendingRefresh = new Promise<void>((resolve) => {
      finishRefresh = resolve;
    });

    publishOfflineSession(restoredSession, target, {
      invalidate: () => {
        gate.recordCreate();
        calls.push("invalidate");
      },
      upsert: (session) => {
        expect(session).toBe(restoredSession);
        calls.push("upsert");
      },
      removeOffline: () => calls.push("remove-offline"),
      activate: (sessionId) => {
        expect(sessionId).toBe(restoredSession.session_id);
        calls.push("activate");
      },
      refreshSessions: () => {
        calls.push("refresh-sessions");
        return pendingRefresh;
      },
      refreshAgentPool: () => {
        calls.push("refresh-pool");
        return pendingRefresh;
      },
    });

    expect(oldList()).toBe(false);
    expect(calls).toEqual(["invalidate", "upsert", "remove-offline", "activate"]);
    await Promise.resolve();
    expect(calls).toEqual([
      "invalidate",
      "upsert",
      "remove-offline",
      "activate",
      "refresh-sessions",
      "refresh-pool",
    ]);

    finishRefresh();
  });
});
