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

it("does not let a late status poll undo a disconnect", async () => {
  const connected = { servers: { docs: { status: "connected", tool_count: 1 } } };
  const disconnected = { servers: { docs: { status: "disconnected" } } };
  let resolvePoll: (value: typeof connected) => void = () => {};
  const pending = new Promise<typeof connected>((resolve) => { resolvePoll = resolve; });
  let reads = 0;
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
    getSessionMcp: vi.fn().mockImplementation(() => {
      reads += 1;
      return reads === 1 ? Promise.resolve(connected) : reads === 2 ? pending : Promise.resolve(disconnected);
    }),
    disconnectMcp: vi.fn().mockResolvedValue({ status: "disconnected" }),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
  const button = Array.from(element.querySelectorAll("button")).find((item) => item.textContent === "Disconnect");
  expect(button).toBeDefined();
  await act(async () => { button?.click(); });
  expect(element.textContent).toContain("Not Connected");
  await act(async () => { resolvePoll(connected); await pending; });
  expect(element.textContent).toContain("Not Connected");
  expect(element.textContent).not.toContain("Connected · 1 Tool");
});
