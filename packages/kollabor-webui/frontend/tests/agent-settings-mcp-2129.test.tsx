// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Session } from "@/api";
import { AGENT_SETTINGS_TABS } from "@/components/panels/AgentSettings";
import { PanelHost } from "@/components/panels/PanelHost";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));

const PLUGINS = "Agents share their plugins. Choose them in Settings > Plugins.";
const START = "Start a chat to see its MCP servers.";
const EMPTY = "No MCP servers are listed for this chat.";
const UNAVAILABLE = "MCP server status is unavailable.";

type Api = {
  getSessionMcp: ReturnType<typeof vi.fn>;
  listMcpServers: ReturnType<typeof vi.fn>;
  listAgentTypes: ReturnType<typeof vi.fn>;
  loadConfig: ReturnType<typeof vi.fn>;
};

let host: HTMLDivElement;
let root: Root;

function createApi(): Api {
  return {
    getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }),
    listMcpServers: vi.fn().mockResolvedValue({ servers: {} }),
    listAgentTypes: vi.fn().mockResolvedValue({ types: [], count: 0 }),
    loadConfig: vi.fn().mockResolvedValue({}),
  };
}

function session(sessionId: string, extras: Partial<Session> = {}): Session {
  return { session_id: sessionId, identity: "Coder", agent: "coder", workspace: "/work", ...extras };
}

async function render(api: Api, current = session("session-a"), agentTab: "mcp-servers" | "plugins" = "mcp-servers") {
  await act(async () => {
    root.render(
      <PanelHost
        api={api as unknown as EngineApi}
        session={current}
        profiles={[]}
        open
        onOpenChange={() => {}}
        tab="session"
        onTabChange={() => {}}
        intent={null}
        onChanged={() => {}}
        onSessionUpdated={() => {}}
        mode="agent"
        agentTab={agentTab}
        onAgentTabChange={() => {}}
      />,
    );
  });
  await act(async () => {});
}

function pane(label: string): HTMLElement | null {
  return document.body.querySelector(`[role="tabpanel"][aria-label="${label}"]`);
}
function text(label = "MCP Servers"): string { return pane(label)?.textContent ?? ""; }

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Agent Settings MCP Servers and Plugins tabs (#2129)", () => {
  it("places both read-only tabs after Skills with their approved labels", () => {
    expect(AGENT_SETTINGS_TABS.map(({ id }) => id)).toEqual([
      "session", "system-prompt", "agent-type", "appearance", "tools", "skills", "mcp-servers", "plugins",
    ]);
    const settingsTabs = AGENT_SETTINGS_TABS.map(({ id, label }) => [id, label]);
    expect(settingsTabs.slice(-2)).toEqual([["mcp-servers", "MCP Servers"], ["plugins", "Plugins"]]);
  });

  it("shows the no-session sentence without making an MCP request", async () => {
    const api = createApi();
    await render(api, session(""));
    expect(text()).toContain(START);
    expect(api.getSessionMcp).not.toHaveBeenCalled();
  });

  it("shows loading while the request is pending, and the Plugins tab does not wait for it", async () => {
    let resolve!: (value: unknown) => void;
    const api = createApi();
    api.getSessionMcp.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    await render(api);
    expect(pane("MCP Servers")?.querySelector("[aria-label='Loading MCP servers']")).toBeTruthy();
    await render(api, session("session-a"), "plugins");
    expect(text("Plugins").trim()).toBe(PLUGINS);
    await act(async () => resolve({ servers: {} }));
  });

  it("shows a distinct empty state for a successful empty response", async () => {
    const api = createApi();
    api.getSessionMcp.mockResolvedValueOnce({ servers: {} });
    await render(api);
    expect(text()).toContain(EMPTY);
    expect(text()).not.toContain(UNAVAILABLE);
  });

  it("shows only the fixed unavailable sentence for request failures", async () => {
    const api = createApi();
    api.getSessionMcp.mockRejectedValueOnce(new Error("private daemon response detail"));
    await render(api);
    expect(text()).toContain(UNAVAILABLE);
    expect(text()).not.toContain("private daemon response detail");
    expect(text()).not.toContain(EMPTY);
  });

  it.each([
    ["invalid JSON", new SyntaxError("Unexpected token in JSON")],
    ["missing servers", {}],
    ["servers of the wrong type", { servers: [] }],
    ["a row with an invalid status", { servers: { alpha: { status: "failed" } } }],
    ["a connected row without a count", { servers: { alpha: { status: "connected" } } }],
    ["a connected row with a non-integer count", { servers: { alpha: { status: "connected", tool_count: 1.5 } } }],
    ["a null row", { servers: { alpha: null } }],
  ])("treats %s as unavailable rather than empty", async (_label, reply) => {
    const api = createApi();
    if (reply instanceof Error) api.getSessionMcp.mockRejectedValueOnce(reply);
    else api.getSessionMcp.mockResolvedValueOnce(reply);
    await render(api);
    expect(text()).toContain(UNAVAILABLE);
    expect(text()).not.toContain(EMPTY);
  });

  it("shows one sentence on the Plugins tab in every MCP state", async () => {
    const api = createApi();
    api.getSessionMcp.mockRejectedValueOnce(new Error("private detail"));
    await render(api);
    await render(api, session("session-a"), "plugins");
    expect(text("Plugins").trim()).toBe(PLUGINS);
    expect(api.getSessionMcp).toHaveBeenCalledTimes(1);
  });

  it("queries the new target and ignores a late reply from the previous target", async () => {
    let finishOld!: (value: unknown) => void;
    const api = createApi();
    api.getSessionMcp
      .mockReturnValueOnce(new Promise((resolve) => { finishOld = resolve; }))
      .mockResolvedValueOnce({ servers: { current: { status: "connected", tool_count: 2 } } });
    await render(api, session("old-session"));
    await render(api, session("new-session"));
    expect(api.getSessionMcp).toHaveBeenNthCalledWith(1, "old-session");
    expect(api.getSessionMcp).toHaveBeenNthCalledWith(2, "new-session");
    await act(async () => finishOld({ servers: { stale: { status: "connected", tool_count: 9 } } }));
    expect(text()).toContain("current");
    expect(text()).toContain("2");
    expect(text()).not.toContain("stale");
  });

  it("keeps a halted target and a selected target that disappeared instead of falling through", async () => {
    const api = createApi();
    api.getSessionMcp.mockImplementation(async (id: string) => ({ servers: { [id]: { status: "connected", tool_count: 0 } } }));
    await render(api, session("halted-session", { halted: "Network halted" }));
    expect(api.getSessionMcp).toHaveBeenLastCalledWith("halted-session");
    expect(text()).toContain("halted-session");

    await render(api, session("selected-but-gone"));
    expect(api.getSessionMcp).toHaveBeenLastCalledWith("selected-but-gone");
    expect(text()).toContain("selected-but-gone");
    expect(text()).not.toContain("halted-session");
  });

  it("renders only response-backed read-only rows, including zero counts", async () => {
    const api = createApi();
    api.getSessionMcp.mockResolvedValueOnce({
      servers: {
        alpha: { status: "connected", tool_count: 0, tools: [{ name: "must-not-render" }] },
        beta: { status: "disconnected", error: "private failure detail" },
      },
    });
    await render(api);
    expect(text()).toContain("alpha");
    expect(text()).toContain("Connected");
    expect(text()).toContain("0");
    expect(text()).toContain("beta");
    expect(text()).toContain("Not Connected");
    expect(text()).not.toContain("must-not-render");
    expect(text()).not.toContain("private failure detail");
    expect(pane("MCP Servers")?.querySelector("button[aria-pressed]")).toBeNull();
    expect(Array.from(pane("MCP Servers")?.querySelectorAll("button") ?? []).some((item) => item.textContent?.includes("alpha"))).toBe(false);
  });

  it("names the tool count on connected rows", async () => {
    const api = createApi();
    api.getSessionMcp.mockResolvedValueOnce({
      servers: {
        alpha: { status: "connected", tool_count: 3 },
        beta: { status: "connected", tool_count: 1 },
        gamma: { status: "connected", tool_count: 0 },
      },
    });
    await render(api);
    expect(text()).toContain("Connected · 3 Tools");
    expect(text()).toContain("Connected · 1 Tool");
    expect(text()).not.toContain("1 Tools");
    expect(text()).toContain("Connected · 0 Tools");
  });
});
