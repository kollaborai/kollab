// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { SessionPanel } from "@/components/shell/SessionPanel";
import type { EngineApi, Session } from "@/api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

it("shows a successful connection in the server row", async () => {
  window.matchMedia = (() => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })) as unknown as typeof window.matchMedia;
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  const onStatus = vi.fn();
  let connected = false;
  const api = {
    getSessionContext: vi.fn(async () => ({ used: 0, window: 0, status: "idle" })),
    getSessionMcp: vi.fn(async () => ({ servers: { memory: { status: connected ? "connected" : "offline" } } })),
    listMcpServers: vi.fn(async () => ({ servers: { memory: { command: "missing" } } })),
    connectMcp: vi.fn(async () => { connected = true; return { status: "connected" }; }),
  } as unknown as EngineApi;
  const session = { session_id: "s", name: "chat", workspace: "/work", approval_mode: "default" } as Session;
  await act(async () => root.render(<SessionPanel api={api} session={session} profiles={[]} pool={[]} onStatus={onStatus} onSessionUpdated={() => {}} onOpenSettings={() => {}} view="chat" onViewChange={() => {}} sheetOpen={false} onSheetOpenChange={() => {}} />));
  const click = async (name: string) => {
    const button = [...document.querySelectorAll("button")].find((el) => el.textContent?.trim().startsWith(name) || el.getAttribute("aria-label") === name);
    expect(button).toBeTruthy();
    await act(async () => button!.click());
  };
  await click("MCP Servers");
  await click("Connect");
  expect(document.body.textContent).toContain("Connected");
  expect(onStatus).toHaveBeenCalledWith("memory: connected");
  await act(async () => root.unmount());
  host.remove();
});
