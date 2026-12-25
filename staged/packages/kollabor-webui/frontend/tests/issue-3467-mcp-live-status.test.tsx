// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";

let element: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.useFakeTimers();
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div");
  document.body.append(element);
  root = createRoot(element);
});

afterEach(async () => {
  await act(async () => root.unmount());
  element.remove();
  vi.useRealTimers();
});

it("refreshes a changed server while the MCP panel remains open", async () => {
  let name = "old tool";
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
    getSessionMcp: vi.fn().mockImplementation(async () => ({ servers: {
      docs: { status: "connected", tool_count: 1, tool_details: [{ name, display_name: name }] },
    } })),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  expect(element.textContent).toContain("old tool");
  name = "new tool";
  await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
  expect(element.textContent).toContain("new tool");
  expect(element.textContent).not.toContain("old tool");
});
