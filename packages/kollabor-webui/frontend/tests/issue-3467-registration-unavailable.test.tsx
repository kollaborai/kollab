// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";

it.each([
  ["registration_unavailable", "Unlock credential storage or configure it again in Manage Servers."],
  ["connection_guard_busy", "Another MCP setup is in progress. Try again."],
  ["connection_guard_unavailable", "Kollab could not access local connection storage. Check permissions and try again."],
])("explains the MCP error %s", async (errorCode, message) => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {
      docs: { status: "disconnected", error_code: errorCode },
    } }),
  } as unknown as EngineApi;
  try {
    await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
    expect(element.textContent).toContain(message);
  } finally {
    await act(async () => root.unmount());
    element.remove();
  }
});
