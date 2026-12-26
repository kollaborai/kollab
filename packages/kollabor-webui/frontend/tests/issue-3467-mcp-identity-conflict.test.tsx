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

it("explains when conflicting tool identities prevented connection", async () => {
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {
      docs: { status: "disconnected", error_code: "tool_identity_collision" },
    } }),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  expect(element.textContent).toContain("The server returned conflicting tool identities. Contact its owner before retrying.");
  expect(element.textContent).toContain("Not Connected");
});
