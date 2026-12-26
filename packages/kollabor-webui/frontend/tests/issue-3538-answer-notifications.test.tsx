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
