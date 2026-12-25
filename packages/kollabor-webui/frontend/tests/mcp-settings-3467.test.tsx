// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";
import { McpSettings } from "@/components/panels/McpSettings";
import { SETTINGS_TABS } from "@/components/panels/panel-model";

let element: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div"); document.body.append(element); root = createRoot(element);
});
afterEach(async () => { await act(async () => root.unmount()); element.remove(); });

describe("MCP settings (#3467)", () => {
  it("places MCP immediately below PhoneLink and shows saved remote definitions", async () => {
    const ids = SETTINGS_TABS.map((item) => item.id);
    expect(ids.indexOf("mcp")).toBe(ids.indexOf("phonelink") + 1);
    const api = { listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http", enabled: true } } }) } as unknown as EngineApi;
    await act(async () => root.render(<McpSettings api={api} />));
    expect(element.textContent).toContain("docs");
    expect(element.textContent).toContain("Remote HTTP");
    expect(element.textContent).toContain("Add Server");
  });

  it("connects a saved definition for the selected agent and reports actual state", async () => {
    const api = {
      listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
      getSessionMcp: vi.fn().mockResolvedValueOnce({ servers: {} }).mockResolvedValue({ servers: { docs: { status: "connected", tool_count: 1 } } }),
      connectMcp: vi.fn().mockResolvedValue({ status: "connected" }),
    } as unknown as EngineApi;
    await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
    const connect = [...element.querySelectorAll("button")].find((button) => button.textContent === "Connect");
    expect(connect).toBeTruthy();
    await act(async () => connect?.click());
    expect(api.connectMcp).toHaveBeenCalledWith("agent-a", "docs");
    expect(element.textContent).toContain("Connected · 1 Tool");
  });

  it("does not claim connected when the daemon only enabled the server", async () => {
    const api = {
      listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http" } } }),
      getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
      connectMcp: vi.fn().mockResolvedValue({ status: "enabled" }),
    } as unknown as EngineApi;
    await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
    const connect = [...element.querySelectorAll("button")].find((button) => button.textContent === "Connect");
    await act(async () => connect?.click());
    expect(element.textContent).toContain("Could not connect docs");
    expect(element.textContent).not.toContain("Connected ·");
  });
});
