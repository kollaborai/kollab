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
  vi.restoreAllMocks();
});

it("reports that the server disconnected after sign-in", async () => {
  vi.spyOn(window, "open").mockImplementation(() => null);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockResolvedValue({
      status: "authorization_required", attempt_id: "attempt", authorization_url: "https://auth.example/authorize",
    }),
    mcpAuthorizationStatus: vi.fn().mockResolvedValue({ status: "disconnected" }),
    cancelMcpAuthorization: vi.fn().mockResolvedValue({ status: "cancelled" }),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  const connect = [...element.querySelectorAll("button")].find((button) => button.textContent === "Connect");
  await act(async () => connect?.click());
  expect(element.textContent).toContain("Server disconnected after sign-in.");
  expect(element.textContent).not.toContain("was not completed");
});
