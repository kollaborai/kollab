// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, type EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";

afterEach(() => vi.restoreAllMocks());

it("explains how to recover when the agent cannot confirm its callback", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({
      servers: {
        protected: { status: "disconnected", error_code: "connection_guard_unavailable" },
        sibling: { status: "disconnected", error_code: "secure_url_query_unavailable" },
      },
    }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockRejectedValue(new ApiError("conflict", 409, {
      detail: { code: "mcp_callback_mismatch" },
    })),
    cancelMcpAuthorization: vi.fn(),
    cancelRemoteMcpAuthorization: vi.fn(),
  };
  try {
    await act(async () => root.render(<AgentMcpServers api={api as unknown as EngineApi} sessionId="agent-a" />));
    expect(element.textContent).toContain("Kollab could not access local connection storage.");
    const button = [...element.querySelectorAll("button")].find((item) => item.textContent === "Connect");
    await act(async () => button?.click());
    expect(element.textContent).toContain("The agent could not confirm its sign-in address. Restart the agent and try again.");
    expect(element.textContent).not.toContain("Kollab could not access local connection storage.");
    expect(element.textContent).toContain("The saved server URL is locked.");
  } finally {
    await act(async () => root.unmount());
    element.remove();
  }
});

it("does not render arbitrary details from another conflict", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockRejectedValue(new ApiError("fixture-private-value", 409, {
      detail: { code: "other", message: "fixture-private-value" },
    })),
    cancelMcpAuthorization: vi.fn(),
    cancelRemoteMcpAuthorization: vi.fn(),
  };
  try {
    await act(async () => root.render(<AgentMcpServers api={api as unknown as EngineApi} sessionId="agent-a" />));
    const button = [...element.querySelectorAll("button")].find((item) => item.textContent === "Connect");
    await act(async () => button?.click());
    expect(element.textContent).toContain("Could not connect protected.");
    expect(element.textContent).not.toContain("fixture-private-value");
  } finally {
    await act(async () => root.unmount());
    element.remove();
  }
});

it("shows a new server status error after the attempted connection", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn()
      .mockResolvedValueOnce({ servers: { protected: { status: "disconnected", error_code: "connection_guard_unavailable" } } })
      .mockResolvedValue({ servers: { protected: { status: "disconnected", error_code: "secure_url_query_unavailable" } } }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockRejectedValue(new ApiError("conflict", 409, {
      detail: { code: "mcp_callback_mismatch" },
    })),
    cancelMcpAuthorization: vi.fn(),
    cancelRemoteMcpAuthorization: vi.fn(),
  };
  try {
    await act(async () => root.render(<AgentMcpServers api={api as unknown as EngineApi} sessionId="agent-a" />));
    expect(element.textContent).toContain("Kollab could not access local connection storage.");
    await act(async () => [...element.querySelectorAll("button")].find((item) => item.textContent === "Connect")?.click());
    expect(element.textContent).toContain("The saved server URL is locked.");
  } finally {
    await act(async () => root.unmount());
    element.remove();
  }
});
