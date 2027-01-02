import { describe, expect, it, vi } from "vitest";
import { resolveStartChoice } from "../src/components/shell/pick-start";
import { startOfflineWake, type OfflineWakeTarget } from "../src/components/shell/offline-wake";

const target: OfflineWakeTarget = {
  identity: "lapis",
  workspace: "/work/project",
  conversationId: "conversation-7",
};

const session = {
  session_id: "session-7",
  identity: target.identity,
  workspace: target.workspace,
  conversation_id: target.conversationId,
};

describe("issue #4003 rejected profile preflight", () => {
  it("fails before creating a session when an offline agent's profile lookup rejects", async () => {
    const profileLookupError = new Error("profile lookup rejected");
    const create = vi.fn(async () => session);
    const result = await startOfflineWake({
      target,
      allowCreate: true,
      preflight: () => resolveStartChoice({
        shown: { profile: "shown", provider: "", model: "", effort: "" },
        folder: target.workspace,
        startedFor: null,
        pickedByHand: false,
        forOfflineAgent: true,
        folderDefault: async () => {
          throw profileLookupError;
        },
      }),
      create,
      listSessions: async () => [],
      timeouts: { preflightMs: 10, createMs: 10, listMs: 10, reconcileDelaysMs: [0] },
    });

    expect(result).toMatchObject({ status: "failed", stage: "preflight", error: profileLookupError });
    expect(create).not.toHaveBeenCalled();
  });
});
