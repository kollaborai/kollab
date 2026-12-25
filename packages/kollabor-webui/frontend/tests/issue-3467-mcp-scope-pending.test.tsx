// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";

let element: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div");
  document.body.append(element);
  root = createRoot(element);
});

afterEach(async () => {
  await act(async () => root.unmount());
  element.remove();
});

it("explains when permission cleanup blocks a tool refresh", async () => {
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {
      docs: { status: "connected", tool_count: 0, error_code: "scope_revoke_pending" },
    } }),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  expect(element.textContent).toContain("Tool changes are waiting for permission cleanup. Disconnect and reconnect to retry.");
});
