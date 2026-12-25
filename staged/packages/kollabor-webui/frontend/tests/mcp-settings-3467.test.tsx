// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";
import { McpSettings } from "@/components/panels/McpSettings";
import { useMcpAuthorization } from "@/components/panels/useMcpAuthorization";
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

  it("preserves the masked URL query when editing other settings", async () => {
    const api = {
      listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http", url: "https://example.com/mcp?••••••••", enabled: true } } }),
      updateMcpServer: vi.fn().mockResolvedValue({ ok: true }),
    } as unknown as EngineApi;
    await act(async () => root.render(<McpSettings api={api} />));
    await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Edit")?.click());
    expect(element.textContent).toContain("URL query parameters are hidden after saving");
    await act(async () => element.querySelector("form")?.requestSubmit());
    expect(api.updateMcpServer).toHaveBeenCalledWith("docs", expect.objectContaining({ url: "https://example.com/mcp?••••••••" }));
  });

  it("requires an explicit URL edit for an old URL with embedded credentials", async () => {
    const api = {
      listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http", url: "https://example.com/mcp?••••••••", enabled: true, url_requires_reentry: true } } }),
    } as unknown as EngineApi;
    await act(async () => root.render(<McpSettings api={api} />));
    const disable = [...element.querySelectorAll("button")].find((button) => button.textContent === "Disable");
    expect(disable?.disabled).toBe(true);
    await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Edit")?.click());
    expect(element.textContent).toContain("Re-enter the full URL without embedded credentials");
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

  it("offers explicit browsing for advertised resources and prompts", async () => {
    const api = {
      listMcpServers: vi.fn().mockResolvedValue({ servers: {} }),
      getSessionMcp: vi.fn().mockResolvedValue({ servers: { docs: { status: "connected", tool_count: 0, capabilities: ["resources", "prompts"] } } }),
    } as unknown as EngineApi;
    await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
    expect(element.textContent).toContain("Connected · 0 Tools");
    expect(element.textContent).toContain("Browse server content");
    expect(element.textContent).toContain("List Resources");
    expect(element.textContent).toContain("List Prompts");
  });

  it("lists readable tool labels while keeping their internal identities", async () => {
    const api = {
      listMcpServers: vi.fn().mockResolvedValue({ servers: {} }),
      getSessionMcp: vi.fn().mockResolvedValue({ servers: { reports: { status: "connected", tool_count: 1, tool_details: [{ name: "mcp_internal_read_report", display_name: "Read the report" }] } } }),
    } as unknown as EngineApi;
    await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
    expect(element.textContent).toContain("View available tools");
    expect(element.textContent).toContain("Read the report");
    expect(element.textContent).not.toContain("mcp_internal_read_report");
    const details = element.querySelector("details");
    expect(details?.open).toBe(false);
    await act(async () => details?.querySelector("summary")?.click());
    expect(details?.open).toBe(true);
  });
});

it("opens authorization only after a protected server requests sign-in", async () => {
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  const url = "https://auth.example/authorize?scope=documents%3Aread%20documents%3Awrite%20offline_access";
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockResolvedValue({ status: "authorization_required", attempt_id: "attempt", authorization_url: url }),
    mcpAuthorizationStatus: vi.fn().mockResolvedValue({ status: "pending" }),
    cancelMcpAuthorization: vi.fn().mockResolvedValue({ status: "cancelled" }),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  expect(open).not.toHaveBeenCalled();
  const connect = [...element.querySelectorAll("button")].find((button) => button.textContent === "Connect");
  await act(async () => connect?.click());
  expect(api.beginMcpAuthorization).toHaveBeenCalledWith("agent-a", "protected");
  expect(open).toHaveBeenCalledWith(url, "_blank", "noopener,noreferrer");
  expect(element.textContent).toContain("Waiting for sign-in");
  expect(element.textContent).toContain("Requested access: documents:read, documents:write, offline_access.");
  expect(element.textContent).toContain("Signing in…");
  const cancel = [...element.querySelectorAll("button")].find((button) => button.textContent === "Cancel");
  await act(async () => cancel?.click());
  expect(api.cancelMcpAuthorization).toHaveBeenCalledWith("agent-a", "protected", "attempt");
  open.mockRestore();
});

it("cancels an in-progress sign-in when the selected agent changes", async () => {
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockResolvedValue({ status: "authorization_required", attempt_id: "attempt", authorization_url: "https://auth.example/authorize" }),
    mcpAuthorizationStatus: vi.fn().mockResolvedValue({ status: "pending" }),
    cancelMcpAuthorization: vi.fn().mockResolvedValue({ status: "cancelled" }),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  const connect = [...element.querySelectorAll("button")].find((button) => button.textContent === "Connect");
  await act(async () => connect?.click());
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-b" />));
  expect(api.cancelMcpAuthorization).toHaveBeenCalledWith("agent-a", "protected", "attempt");
  expect(element.textContent).not.toContain("Waiting for sign-in");
  open.mockRestore();
});

it("does not present a partial scope list when the provider repeats scope parameters", async () => {
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockResolvedValue({ status: "authorization_required", attempt_id: "attempt", authorization_url: "https://auth.example/authorize?scope=read&scope=write" }),
    mcpAuthorizationStatus: vi.fn().mockResolvedValue({ status: "pending" }),
    cancelMcpAuthorization: vi.fn().mockResolvedValue({ status: "cancelled" }),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Connect")?.click());
  expect(element.textContent).toContain("Review requested access on the sign-in page.");
  expect(element.textContent).not.toContain("Requested access:");
  open.mockRestore();
});

it("does not start sign-in for a different agent after a slow connect", async () => {
  let finish: (value: { status: string }) => void = () => undefined;
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
    connectMcp: vi.fn().mockReturnValue(new Promise((resolve) => { finish = resolve; })),
    beginMcpAuthorization: vi.fn(),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  const connect = [...element.querySelectorAll("button")].find((button) => button.textContent === "Connect");
  await act(async () => { connect?.click(); });
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-b" />));
  await act(async () => finish({ status: "auth_required" }));
  expect(api.beginMcpAuthorization).not.toHaveBeenCalled();
});

it("cancels a late sign-in response after the settings panel closes", async () => {
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  let finish: (value: { status: string; attempt_id: string; authorization_url: string }) => void = () => undefined;
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { protected: { type: "http" } } }),
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
    connectMcp: vi.fn().mockResolvedValue({ status: "auth_required" }),
    beginMcpAuthorization: vi.fn().mockReturnValue(new Promise((resolve) => { finish = resolve; })),
    cancelMcpAuthorization: vi.fn().mockResolvedValue({ status: "cancelled" }),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent-a" />));
  const connect = [...element.querySelectorAll("button")].find((button) => button.textContent === "Connect");
  await act(async () => { connect?.click(); });
  expect(api.beginMcpAuthorization).toHaveBeenCalled();
  await act(async () => root.unmount());
  root = createRoot(element);
  await act(async () => finish({ status: "authorization_required", attempt_id: "attempt", authorization_url: "https://auth.example/authorize" }));
  expect(api.cancelMcpAuthorization).toHaveBeenCalledWith("agent-a", "protected", "attempt");
  expect(open).not.toHaveBeenCalled();
  open.mockRestore();
});

it("pauses sign-in status requests while its panel is hidden", async () => {
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  const api = {
    beginMcpAuthorization: vi.fn().mockResolvedValue({ status: "authorization_required", attempt_id: "attempt", authorization_url: "https://auth.example/authorize" }),
    mcpAuthorizationStatus: vi.fn().mockResolvedValue({ status: "pending" }),
    cancelMcpAuthorization: vi.fn().mockResolvedValue({ status: "cancelled" }),
  } as unknown as EngineApi;
  function Fixture({ active }: { active: boolean }) {
    const auth = useMcpAuthorization(api, "agent-a", async () => undefined, () => undefined, active);
    return <button onClick={() => void auth.begin("protected", "agent-a")}>Start</button>;
  }
  await act(async () => root.render(<Fixture active={false} />));
  await act(async () => element.querySelector("button")?.click());
  expect(api.mcpAuthorizationStatus).not.toHaveBeenCalled();
  await act(async () => root.render(<Fixture active />));
  expect(api.mcpAuthorizationStatus).toHaveBeenCalledWith("agent-a", "protected", "attempt");
  open.mockRestore();
});
