// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import type { ChatRow } from "@/chat-stream";
import { respondToPermission } from "@/permission-respond";
import {
  createPhoneAppLockController,
  defaultBiometricSettings,
  isPhoneSecuritySettingsVisible,
  requireApprovalAuthentication,
  setAuthenticatorForTests,
} from "@/phonelink/biometric";

const owner = {
  tool_id: "terminal",
  permission_id: "permission-1",
  request_id: "request-1",
  source: "acp",
};

const rows = (): ChatRow[] => [{
  id: "row-1",
  seq: 1,
  kind: "tool",
  role: "assistant",
  turn_id: "turn-1",
  status: "requires-action",
  parts: [{
    type: "tool-call",
    tool_call_id: "call-1",
    tool_name: "request_permission",
    args: { ...owner, tool_name: "terminal", command: "ls" },
  }],
  created_at: "2026-12-12T00:00:00Z",
} as unknown as ChatRow];

function permissionApi() {
  return {
    getPermissions: vi.fn(async () => ({ pending_prompts: [{ type: "permission_request", ...owner }] })),
    request: vi.fn(async () => ({ ok: true })),
  } as unknown as Pick<EngineApi, "getPermissions" | "request">;
}

function answerApproval(
  api: Pick<EngineApi, "getPermissions" | "request">,
  authorizeApproval: () => Promise<void>,
) {
  const currentRows = rows();
  return respondToPermission({
    api,
    sessionId: "session-1",
    toolCallId: "call-1",
    args: { ...owner, tool_name: "terminal", command: "ls" },
    answer: { decision: "approve", scope: "once" },
    rows: () => currentRows,
    authorizeApproval,
  });
}

describe("phone biometric lock (#2152)", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-12T12:00:00Z"));
  });

  afterEach(() => {
    setAuthenticatorForTests(null);
    vi.useRealTimers();
  });

  it("waits for mocked authentication before approving and leaves a cancelled approval pending", async () => {
    let finishAuthentication!: () => void;
    let signalAuthenticationStarted!: () => void;
    let cancelAuthentication = false;
    const authenticationStarted = new Promise<void>((resolve) => { signalAuthenticationStarted = resolve; });
    const auth = {
      checkStatus: vi.fn(async () => ({ isAvailable: true, biometryType: 2 })),
      authenticate: vi.fn(() => {
        signalAuthenticationStarted();
        if (cancelAuthentication) return Promise.reject(new Error("userCancel"));
        return new Promise<void>((resolve) => { finishAuthentication = resolve; });
      }),
    };
    setAuthenticatorForTests(auth);

    const api = permissionApi();
    const result = answerApproval(api, () => requireApprovalAuthentication(true));
    await authenticationStarted;
    expect(auth.authenticate).toHaveBeenCalledTimes(1);
    expect(api.request).not.toHaveBeenCalled();
    expect(auth.authenticate).toHaveBeenCalledWith(
      expect.any(String),
      expect.objectContaining({ allowDeviceCredential: true }),
    );
    finishAuthentication();
    await expect(result).resolves.toBe("answered");
    expect(api.request).toHaveBeenCalledTimes(1);

    cancelAuthentication = true;
    await expect(answerApproval(api, () => requireApprovalAuthentication(true))).rejects.toMatchObject({
      message: "Approval needs Face ID.",
    });
    expect(api.request).toHaveBeenCalledTimes(1);
  });

  it("locks on return at five minutes, but not at four", () => {
    let locked = false;
    const cover = vi.fn();
    const onLock = vi.fn((next: boolean) => { locked = next; });
    const controller = createPhoneAppLockController({
      now: () => Date.now(),
      appLockEnabled: () => true,
      onCover: cover,
      onLock,
    });

    controller.onHidden();
    vi.advanceTimersByTime(4 * 60 * 1000);
    controller.onVisible();
    expect(locked).toBe(false);
    expect(cover).toHaveBeenLastCalledWith(null);

    controller.onHidden();
    vi.advanceTimersByTime(5 * 60 * 1000);
    controller.onVisible();
    expect(locked).toBe(true);
    expect(cover).toHaveBeenLastCalledWith("locked");
  });

  it("shows security settings only in the store phone app and enables both defaults there", () => {
    expect(isPhoneSecuritySettingsVisible(false, "/relay/v1/phone")).toBe(false);
    expect(isPhoneSecuritySettingsVisible(true, "/")).toBe(false);
    expect(isPhoneSecuritySettingsVisible(true, "/relay/v1/phone/chat")).toBe(true);
    expect(defaultBiometricSettings(true)).toEqual({
      requireAppUnlock: true,
      requireCommandApproval: true,
    });
    expect(defaultBiometricSettings(false)).toEqual({
      requireAppUnlock: false,
      requireCommandApproval: false,
    });
  });
});
