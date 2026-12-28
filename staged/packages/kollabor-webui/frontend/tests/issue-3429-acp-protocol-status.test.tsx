// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import type { EngineApi, Session } from "@/api";
import { SessionPanel } from "@/components/shell/SessionPanel";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

it("shows the negotiated ACP protocol in session details", async () => {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root: Root = createRoot(host);
  const session = {
    session_id: "s1", name: "Chat", identity: "lapis", workspace: "/work",
    approval_mode: "default", harness: "Codex", provider: "acp", protocol: "ACP protocol: v2",
  } as Session;
  const api = {
    getSessionContext: vi.fn(async () => ({ used: 0, window: 100, hard_cap: 100,
      threshold: 75, threshold_source: "automatic", estimated: true, status: "idle", source: "daemon" as const })),
    getSessionMcp: vi.fn(async () => ({ servers: {} })), listMcpServers: vi.fn(async () => ({ servers: {} })),
  } as unknown as EngineApi;
  try {
    await act(async () => root.render(<SessionPanel api={api} session={session} profiles={[]} pool={[]}
      onStatus={() => {}} onSessionUpdated={() => {}} onOpenSettings={() => {}} onHistoryCleared={async () => {}}
      view="chat" onViewChange={() => {}} sheetOpen={false} onSheetOpenChange={() => {}} />));
    expect(host.textContent).toContain("ACP protocol: v2");
  } finally {
    act(() => root.unmount());
    host.remove();
  }
});
