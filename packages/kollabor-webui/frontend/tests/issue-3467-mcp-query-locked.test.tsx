// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";

it("explains how to recover a locked server URL", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {
      docs: { status: "disconnected", error_code: "secure_url_query_unavailable" },
    } }),
  } as unknown as EngineApi;
  try {
    await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
    expect(element.textContent).toContain("Unlock credential storage or re-enter the URL in Manage Servers.");
  } finally {
    await act(async () => root.unmount());
    element.remove();
  }
});
