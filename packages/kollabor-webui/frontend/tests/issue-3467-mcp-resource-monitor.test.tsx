// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";

it("warns when a read resource cannot be monitored for updates", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: {} }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {
      docs: { status: "connected", tool_count: 0, capabilities: ["resources"], resource_notifications_available: false },
    } }),
  } as unknown as EngineApi;
  try {
    await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
    expect(element.textContent).toContain("Resource updates are unavailable. Read the resource again before using it.");
    expect(element.textContent).toContain("Connected · 0 Tools");
  } finally {
    await act(async () => root.unmount());
    element.remove();
  }
});
