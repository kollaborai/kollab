import { afterEach, describe, expect, it, vi } from "vitest";
import { EngineApi } from "../src/api";

describe("remote adapter installation", () => {
  afterEach(() => vi.useRealTimers());

  it("starts and polls the selected device until installation succeeds", async () => {
    vi.useFakeTimers();
    const api = new EngineApi();
    const request = vi.spyOn(api, "request")
      .mockResolvedValueOnce(Response.json({ state: "installing", message: "" }))
      .mockResolvedValueOnce(Response.json({ state: "installing", message: "" }))
      .mockResolvedValueOnce(Response.json({ state: "done", message: "" }));
    const result = api.remoteDeviceSettings("agent@other").installAcpAdapter("codex-cli");
    await vi.advanceTimersByTimeAsync(4000);
    expect(await result).toEqual({ success: true, message: "" });
    expect(request.mock.calls.map(([path, init]) => [path, JSON.parse(String(init?.body))])).toEqual([
      ["/sessions/agent%40other/agent-settings/adapter_install", { adapter: "codex-cli" }],
      ["/sessions/agent%40other/agent-settings/adapter_install_state", { adapter: "codex-cli" }],
      ["/sessions/agent%40other/agent-settings/adapter_install_state", { adapter: "codex-cli" }],
    ]);
  });

  it("returns a remote failure message", async () => {
    vi.useFakeTimers();
    const api = new EngineApi();
    vi.spyOn(api, "request").mockResolvedValueOnce(Response.json({ state: "installing", message: "" }))
      .mockResolvedValueOnce(Response.json({ state: "failed", message: "Installation failed." }));
    const result = api.remoteDeviceSettings("other").installAcpAdapter("claude-code");
    await vi.advanceTimersByTimeAsync(2000);
    expect(await result).toEqual({ success: false, message: "Installation failed." });
  });

  it("returns immediately when already done", async () => {
    vi.useFakeTimers();
    const api = new EngineApi();
    const request = vi.spyOn(api, "request").mockResolvedValue(Response.json({ state: "done", message: "" }));
    expect(await api.remoteDeviceSettings("other").installAcpAdapter("claude-code")).toEqual({ success: true, message: "" });
    expect(request).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("stops after ten minutes and allows another attempt", async () => {
    vi.useFakeTimers();
    const api = new EngineApi();
    const request = vi.spyOn(api, "request").mockImplementation(async () => Response.json({ state: "installing", message: "" }));
    const remote = api.remoteDeviceSettings("other");
    const result = remote.installAcpAdapter("codex-cli");
    await vi.advanceTimersByTimeAsync(600000);
    expect(await result).toEqual({ success: false, message: "The install is taking longer than expected. Press Install to check again." });
    expect(request).toHaveBeenCalledTimes(300);
    request.mockResolvedValueOnce(Response.json({ state: "done", message: "" }));
    expect(await remote.installAcpAdapter("codex-cli")).toEqual({ success: true, message: "" });
    expect(request.mock.calls.at(-1)?.[0]).toBe("/sessions/other/agent-settings/adapter_install");
  });

  it("stops at the deadline when a state poll stays pending", async () => {
    vi.useFakeTimers();
    const api = new EngineApi();
    const request = vi.spyOn(api, "request")
      .mockResolvedValueOnce(Response.json({ state: "installing", message: "" }))
      .mockImplementationOnce(() => new Promise<Response>(() => {}));
    const settled = vi.fn();
    void api.remoteDeviceSettings("other").installAcpAdapter("codex-cli").then(settled);

    await vi.advanceTimersByTimeAsync(2000);
    expect(request).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(598000);

    expect(settled).toHaveBeenCalledWith({
      success: false,
      message: "The install is taking longer than expected. Press Install to check again.",
    });
  });

  it("passes errors through and returns idle messages", async () => {
    const api = new EngineApi();
    const error = new Error("Disconnected");
    const request = vi.spyOn(api, "request").mockRejectedValueOnce(error)
      .mockResolvedValueOnce(Response.json({ state: "idle", message: "Stopped" }));
    const remote = api.remoteDeviceSettings("other");
    await expect(remote.installAcpAdapter("codex-cli")).rejects.toBe(error);
    expect(await remote.installAcpAdapter("codex-cli")).toEqual({ success: false, message: "Stopped" });
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("keeps local installs on the local endpoint", async () => {
    const api = new EngineApi();
    const request = vi.spyOn(api, "request").mockResolvedValue(Response.json({ success: true, message: "" }));
    await api.installAcpAdapter("codex-cli");
    expect(request).toHaveBeenCalledWith("/profiles/acp/install", {
      method: "POST", body: JSON.stringify({ adapter: "codex-cli" }),
    });
  });
});
