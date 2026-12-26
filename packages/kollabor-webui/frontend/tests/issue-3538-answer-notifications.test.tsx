import { describe, expect, it, vi } from "vitest";
import { answerNotedPermission } from "../src/permission-respond";
const prompt = { tool_id: "tool", permission_id: "new", acp_options: [{ optionId: "yes", kind: "allow_once" }, { optionId: "no", kind: "reject_once" }] };
describe("notification answers", () => {
  it("never answers a newer prompt", async () => {
    const api = { getPermissions: vi.fn(async () => ({ pending_prompts: [prompt] })), request: vi.fn() };
    expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "old", decision: "approve", authorizeApproval: vi.fn() })).toBe("stale");
    expect(api.request).not.toHaveBeenCalled();
  });
  it("authenticates and sends the exact option once", async () => {
    const api = { getPermissions: vi.fn(async () => ({ pending_prompts: [prompt] })), request: vi.fn(async (_path: string, _init: RequestInit) => ({})) };
    const authorizeApproval = vi.fn(async () => {});
    expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "approve", authorizeApproval })).toBe("answered");
    expect(authorizeApproval).toHaveBeenCalledOnce();
    expect(JSON.parse(api.request.mock.calls[0][1].body as string)).toMatchObject({ tool_id: "tool", permission_id: "new", scope: "once", option_id: "yes" });
  });
});

it("denies without authentication", async () => {
  const api = { getPermissions: vi.fn(async () => ({ pending_prompts: [prompt] })), request: vi.fn(async (_path: string, _init: RequestInit) => ({})) };
  const authorizeApproval = vi.fn();
  expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "deny", authorizeApproval })).toBe("answered");
  expect(authorizeApproval).not.toHaveBeenCalled();
  expect(JSON.parse(api.request.mock.calls[0][1].body as string).option_id).toBe("no");
});
it("does not send after cancelled authentication", async () => {
  const api = { getPermissions: vi.fn(async () => ({ pending_prompts: [prompt] })), request: vi.fn() };
  await expect(answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "approve", authorizeApproval: async () => { throw new Error("cancelled"); } })).rejects.toThrow("cancelled");
  expect(api.request).not.toHaveBeenCalled();
});
it("reports a conflict and an unreachable computer", async () => {
  const api = { getPermissions: vi.fn(async () => ({ pending_prompts: [prompt] })), request: vi.fn(async () => { throw { status: 409 }; }) };
  expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "deny" })).toBe("stale");
  api.getPermissions.mockRejectedValueOnce(new TypeError("offline"));
  expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "deny" })).toBe("offline");
});
it("allows only one concurrent answer", async () => {
  let release!: (value: { pending_prompts: typeof prompt[] }) => void;
  const api = { getPermissions: vi.fn(() => new Promise<{ pending_prompts: typeof prompt[] }>((resolve) => { release = resolve; })), request: vi.fn(async () => ({})) };
  const input = { api: api as never, sessionId: "chat", permissionId: "new", decision: "deny" as const };
  const first = answerNotedPermission(input);
  expect(await answerNotedPermission(input)).toBe("stale");
  release({ pending_prompts: [prompt] });
  expect(await first).toBe("answered");
  expect(api.request).toHaveBeenCalledOnce();
});

it("expires after one minute and waits for unlock", async () => {
  const { notificationAnswerIsFresh } = await import("../src/phonelink/notifications");
  const { setPhoneLocked, whenPhoneUnlocked } = await import("../src/phonelink/biometric");
  expect(notificationAnswerIsFresh(1000, 61000)).toBe(true);
  expect(notificationAnswerIsFresh(1000, 62000)).toBe(false);
  setPhoneLocked(true);
  const opened = vi.fn();
  const pending = whenPhoneUnlocked().then(opened);
  await Promise.resolve();
  expect(opened).not.toHaveBeenCalled();
  setPhoneLocked(false);
  await pending;
  expect(opened).toHaveBeenCalledOnce();
});

it("rechecks the permission after authentication", async () => {
  const api = { getPermissions: vi.fn().mockResolvedValueOnce({ pending_prompts: [prompt] }).mockResolvedValueOnce({ pending_prompts: [{ ...prompt, permission_id: "later" }] }), request: vi.fn() };
  expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "approve", authorizeApproval: async () => {} })).toBe("stale");
  expect(api.request).not.toHaveBeenCalled();
});
it("does not choose a different option if once is unavailable", async () => {
  const api = { getPermissions: vi.fn(async () => ({ pending_prompts: [{ ...prompt, acp_options: [{ optionId: "always", kind: "allow_always" }] }] })), request: vi.fn() };
  expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "approve", authorizeApproval: async () => {} })).toBe("stale");
  expect(api.request).not.toHaveBeenCalled();
});

it("accepts an empty options list as a normal prompt", async () => {
  const api = { getPermissions: vi.fn(async () => ({ pending_prompts: [{ ...prompt, acp_options: [] }] })), request: vi.fn(async () => ({})) };
  expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "deny" })).toBe("answered");
});
it("does not claim a failed post was never approved", async () => {
  const api = { getPermissions: vi.fn(async () => ({ pending_prompts: [prompt] })), request: vi.fn(async () => { throw new TypeError("connection lost"); }) };
  expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "deny" })).toBe("unsent");
});
it("expires while waiting for unlock", async () => {
  const { answerFromNotification } = await import("../src/phonelink/notifications");
  let now = 1000;
  const answer = vi.fn();
  await answerFromNotification({ session: "chat", approval: "new", answer: "allow", at: 1000 }, async () => { now = 62000; }, () => now, answer);
  expect(answer).not.toHaveBeenCalled();
});

it("opens a queued action when the session list is offline", async () => {
  const { notificationTapQueue } = await import("../src/phonelink/notifications");
  const open = vi.fn();
  const queue = notificationTapQueue(open);
  queue.receive({ session: "chat", approval: "new", answer: "deny", at: 1 });
  queue.offline();
  queue.resolve([{ session_id: "chat" }]);
  expect(open).toHaveBeenCalledExactlyOnceWith({ session: "chat", approval: "new", answer: "deny", at: 1 });
});

it("reports a server error while reading as offline without posting", async () => {
  const api = { getPermissions: vi.fn().mockRejectedValue({ status: 502 }), request: vi.fn() };
  expect(await answerNotedPermission({ api: api as never, sessionId: "chat", permissionId: "new", decision: "deny" })).toBe("offline");
  expect(api.request).not.toHaveBeenCalled();
});
