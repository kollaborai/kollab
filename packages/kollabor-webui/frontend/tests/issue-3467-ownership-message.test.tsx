// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, type EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";
import { McpSettings } from "@/components/panels/McpSettings";

let element: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
const message = "Stop all Kollab processes on the agent computer. Keep the current files and restore the original sign-in storage if available.";
const settingsMessage = "Stop all Kollab processes on the computer running Kollab. Keep the current files and restore the original sign-in storage if available.";
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div"); document.body.append(element); root = createRoot(element);
});
afterEach(async () => { await act(async () => root.unmount()); element.remove(); });

const button = (name: string) => [...element.querySelectorAll("button")].find((item) => item.textContent === name)!;
const enter = async (name: string, value: string) => {
  const input = element.querySelector<HTMLInputElement>(`input[name=${name}]`)!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};

it("keeps the recovery message visible after the user retries Connect", async () => {
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {
      docs: { status: "disconnected", error_code: "connection_guard_changed" },
    } }),
    connectMcp: vi.fn().mockResolvedValue({ status: "enabled", error_code: "connection_guard_changed" }),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  expect(element.textContent).toContain(message);
  await act(async () => button("Connect").click());
  expect(element.textContent).toContain(message);
});

it("keeps the known ownership status visible if the retry request fails", async () => {
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {
      docs: { status: "disconnected", error_code: "connection_guard_changed" },
    } }),
    connectMcp: vi.fn().mockRejectedValue(new Error("network unavailable")),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  await act(async () => button("Connect").click());
  expect(element.textContent).toContain(message);
});

it("explains an ownership change while sign-in is starting", async () => {
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {
      docs: { status: "disconnected", error_code: "auth_required" },
    } }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockRejectedValue(new ApiError("private fixture detail", 409, {
      detail: { code: "mcp_ownership_changed" },
    })),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  await act(async () => button("Connect").click());
  expect(element.textContent).toContain(message);
  expect(element.textContent).not.toContain("private fixture detail");
});

it("explains changed ownership when saving registration without revealing its secret", async () => {
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: {
      type: "http", url: "https://resource.example/mcp", connection_revision: "a".repeat(64),
    } } }),
    setMcpClientRegistration: vi.fn().mockRejectedValue(new ApiError("fixture-secret", 503, {
      detail: "MCP credential ownership changed",
    })),
  } as unknown as EngineApi;
  await act(async () => root.render(<McpSettings api={api} />));
  await act(async () => button("Edit").click());
  await act(async () => button("Set up client registration").click());
  await enter("registration-issuer", "https://issuer.example/auth");
  await enter("registration-client-id", "client-id");
  await enter("registration-secret", "fixture-secret");
  await act(async () => button("Save client registration").click());
  expect(element.textContent).toContain(settingsMessage);
  expect(element.textContent).not.toContain("fixture-secret");
});
