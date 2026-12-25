// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { SessionPanel } from "@/components/shell/SessionPanel";
import type { EngineApi, Session } from "@/api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

it("shows progress while connecting", async () => {
  window.matchMedia = (() => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })) as unknown as typeof window.matchMedia;
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  const onStatus = vi.fn();
  let finish!: (value: { status: string; reason: string }) => void;
  const response = new Promise<{ status: string; reason: string }>((resolve) => { finish = resolve; });
  const api = {
    getSessionContext: vi.fn(async () => ({ used: 0, window: 0, status: "idle" })),
    getSessionMcp: vi.fn(async () => ({ servers: { memory: { status: "offline" } } })),
    listMcpServers: vi.fn(async () => ({ servers: { memory: { command: "missing" } } })),
    connectMcp: vi.fn(() => response),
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
  expect(document.body.textContent).toContain("Connecting…");
  await act(async () => finish({ status: "enabled", reason: "Executable not found" }));
  expect(document.body.textContent).toContain("Executable not found");
  expect(document.body.textContent).toContain("Offline");
  expect(onStatus).not.toHaveBeenCalledWith("memory: connected");
  await act(async () => root.unmount());
  host.remove();
});
