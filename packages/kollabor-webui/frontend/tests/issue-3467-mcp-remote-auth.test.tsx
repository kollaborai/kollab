// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";

let element: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div");
  document.body.append(element);
  root = createRoot(element);
  vi.spyOn(window, "open").mockImplementation(() => null);
});

afterEach(async () => {
  await act(async () => root.unmount());
  element.remove();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

function fixture(url = "https://issuer.example/authorize") {
  return {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockResolvedValue({
      status: "authorization_required", transport: "remote", attempt_id: "attempt", authorization_url: url,
    }),
    mcpAuthorizationStatus: vi.fn(),
    cancelMcpAuthorization: vi.fn(),
    mcpRemoteAuthorizationStatus: vi.fn().mockResolvedValue({ status: "pending" }),
    cancelRemoteMcpAuthorization: vi.fn().mockResolvedValue({ status: "cancelled" }),
  };
}

async function connect(api: ReturnType<typeof fixture>) {
  await act(async () => root.render(<AgentMcpServers api={api as unknown as EngineApi} sessionId="agent-a" />));
  const button = [...element.querySelectorAll("button")].find((item) => item.textContent === "Connect");
  await act(async () => button?.click());
}

it("polls and cancels a phone sign-in through its remote attempt", async () => {
  const api = fixture();
  await connect(api);
  expect(window.open).toHaveBeenCalledWith("https://issuer.example/authorize", "_blank", "noopener,noreferrer");
  expect(api.mcpRemoteAuthorizationStatus).toHaveBeenCalledWith("agent-a", "protected", "attempt");
  expect(api.mcpAuthorizationStatus).not.toHaveBeenCalled();
  expect(element.textContent).toContain("Waiting for sign-in");
  await act(async () => [...element.querySelectorAll("button")].find((item) => item.textContent === "Cancel")?.click());
  expect(api.cancelRemoteMcpAuthorization).toHaveBeenCalledWith("agent-a", "protected", "attempt");
  expect(api.cancelMcpAuthorization).not.toHaveBeenCalled();
});

it("cancels a remote attempt when the selected agent changes", async () => {
  const api = fixture();
  await connect(api);
  await act(async () => root.render(<AgentMcpServers api={api as unknown as EngineApi} sessionId="agent-b" />));
  expect(api.cancelRemoteMcpAuthorization).toHaveBeenCalledWith("agent-a", "protected", "attempt");
  expect(api.cancelMcpAuthorization).not.toHaveBeenCalled();
});

it("rejects an insecure phone sign-in URL and cancels the remote attempt", async () => {
  const api = fixture("http://localhost/authorize");
  await connect(api);
  expect(window.open).not.toHaveBeenCalled();
  expect(api.cancelRemoteMcpAuthorization).toHaveBeenCalledWith("agent-a", "protected", "attempt");
  expect(element.textContent).toContain("Could not connect protected.");
});

it("does not show a stale connection error while sign-in is pending", async () => {
  const api = fixture();
  api.getSessionMcp.mockResolvedValue({
    servers: { protected: { status: "disconnected", error_code: "connection_guard_unavailable" } },
  });
  await act(async () => root.render(<AgentMcpServers api={api as unknown as EngineApi} sessionId="agent-a" />));
  expect(element.textContent).toContain("Kollab could not access local connection storage.");
  await act(async () => [...element.querySelectorAll("button")].find((item) => item.textContent === "Connect")?.click());
  expect(element.textContent).toContain("Signing in…");
  expect(element.textContent).not.toContain("Kollab could not access local connection storage.");
});

it("refreshes the agent when remote sign-in completes", async () => {
  vi.useFakeTimers();
  const api = fixture();
  api.mcpRemoteAuthorizationStatus.mockResolvedValueOnce({ status: "pending" }).mockResolvedValue({ status: "connected" });
  api.getSessionMcp.mockResolvedValueOnce({ servers: {} }).mockResolvedValue({
    servers: { protected: { status: "connected", tool_count: 1 } },
  });
  await connect(api);
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  expect(element.textContent).toContain("Connected · 1 Tool");
  expect(element.textContent).not.toContain("Waiting for sign-in");
});

it("clears an expired remote attempt and gives retry guidance", async () => {
  const api = fixture();
  api.mcpRemoteAuthorizationStatus.mockRejectedValue(new ApiError("expired", 409, {}));
  await connect(api);
  expect(element.textContent).toContain("Sign-in for protected is no longer pending. Try again.");
  expect(element.textContent).not.toContain("Waiting for sign-in");
});

it("uses encoded remote status and cancellation routes", async () => {
  const api = new EngineApi("http://engine.test");
  vi.spyOn(api, "loadConfig").mockResolvedValue(null);
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValue({
    ok: true, json: async () => ({ status: "pending" }),
  } as Response);
  await api.mcpRemoteAuthorizationStatus("agent/one", "server name", "attempt");
  await api.cancelRemoteMcpAuthorization("agent/one", "server name", "attempt");
  const path = "http://engine.test/sessions/agent%2Fone/mcp/server%20name/authorization/remote/attempt";
  expect(fetch).toHaveBeenNthCalledWith(1, `${path}/poll`, expect.objectContaining({ method: "POST", headers: expect.any(Headers) }));
  expect(fetch).toHaveBeenNthCalledWith(2, path, expect.objectContaining({ method: "DELETE" }));
});
