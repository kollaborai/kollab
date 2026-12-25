// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, type EngineApi, type Session } from "@/api";
import { AgentMcpServers } from "@/components/panels/AgentMcpServers";
import { SessionPanel } from "@/components/shell/SessionPanel";
import { TooltipProvider } from "@/components/ui/tooltip";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  window.matchMedia = ((media: string) => ({ matches: false, media, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

function fixture() {
  let state: "connected" | "failed" | "disconnected" = "connected";
  const disconnectMcp = vi.fn(async () => {
    if (state === "connected") {
      state = "failed";
      throw new ApiError("The server did not stop. Try disconnecting again.", 409, {});
    }
    state = "disconnected";
    return { ok: true, status: "disconnected" };
  });
  const api = {
    disconnectMcp,
    listMcpServers: vi.fn(async () => ({ servers: { docs: { type: "http", url: "https://example.invalid/mcp" } } })),
    getSessionMcp: vi.fn(async () => ({ servers: { docs: state === "connected"
      ? { status: "connected", tool_count: 1, tools: ["read"] }
      : state === "failed" ? { status: "disconnected", error_code: "server_stop_failed" }
        : { status: "disconnected" } } })),
    getSessionContext: vi.fn(async () => ({ used: 1, window: 100, hard_cap: 100, threshold: 75,
      threshold_source: "automatic", estimated: true, status: "idle", source: "daemon" })),
  } as unknown as EngineApi;
  return { api, disconnectMcp };
}

function button(container: ParentNode, label: string) {
  return [...container.querySelectorAll("button")].find((item) => item.textContent?.trim() === label);
}

it("shows a failed stop and offers a retry in agent settings", async () => {
  const { api, disconnectMcp } = fixture();
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent" />));
  await act(async () => button(host, "Disconnect")!.click());
  expect(host.textContent).toContain("Stop Failed");
  expect(host.textContent).toContain("The server did not stop");
  await act(async () => button(host, "Retry Disconnect")!.click());
  expect(disconnectMcp).toHaveBeenCalledTimes(2);
  expect(host.textContent).toContain("Not Connected");
});

it("explains when an older agent cannot confirm a disconnect", async () => {
  const { api } = fixture();
  vi.mocked(api.disconnectMcp).mockRejectedValueOnce(
    new ApiError("conflict", 409, { detail: { code: "mcp_stop_unconfirmed" } }),
  );
  await act(async () => root.render(<AgentMcpServers api={api} sessionId="agent" />));
  await act(async () => button(host, "Disconnect")!.click());
  expect(host.textContent).toContain("The agent could not confirm that the server stopped. Restart the agent and try again.");
  expect(host.textContent).toContain("Connected");
});

it("refreshes the actual stop state and does not announce success in session controls", async () => {
  const { api, disconnectMcp } = fixture();
  const onStatus = vi.fn();
  const noop = () => {};
  await act(async () => root.render(<TooltipProvider><SessionPanel
    api={api} session={{ session_id: "agent", name: "chat", workspace: "/work", approval_mode: "default" } as Session}
    profiles={[]} pool={[]} onStatus={onStatus} onSessionUpdated={noop} onOpenSettings={noop}
    onHistoryCleared={async () => {}} view="chat" onViewChange={noop} sheetOpen={false} onSheetOpenChange={noop}
  /></TooltipProvider>));
  await act(async () => [...host.querySelectorAll("button")].find((item) => item.textContent?.includes("MCP Servers"))!.click());
  const dialog = document.querySelector('[role="dialog"]')!;
  await act(async () => button(dialog, "Disconnect")!.click());
  expect(dialog.textContent).toContain("Stop Failed");
  expect(dialog.textContent).toContain("The server did not stop");
  expect(onStatus).not.toHaveBeenCalledWith("docs: disconnected");
  await act(async () => button(dialog, "Retry Disconnect")!.click());
  expect(disconnectMcp).toHaveBeenCalledTimes(2);
  expect(onStatus).toHaveBeenLastCalledWith("docs: disconnected");
});
