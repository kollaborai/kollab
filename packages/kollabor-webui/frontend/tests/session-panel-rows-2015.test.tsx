// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type EngineApi, type Session } from "@/api";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SessionPanel } from "@/components/shell/SessionPanel";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const session = {
  session_id: "s1",
  name: "chat",
  identity: "lapis",
  workspace: "/work",
  approval_mode: "default",
} as Session;

let host: HTMLDivElement;
let root: Root;
let api: EngineApi;
let setApprovalMode: ReturnType<typeof vi.fn>;
let clearHistory: ReturnType<typeof vi.fn>;
let onHistoryCleared: ReturnType<typeof vi.fn>;
let getSessionContext: ReturnType<typeof vi.fn>;
let compactSession: ReturnType<typeof vi.fn>;

beforeEach(() => {
  window.matchMedia = (() => ({
    matches: false,
    media: "",
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  setApprovalMode = vi.fn(async (_id: string, mode: string) => ({ mode }));
  clearHistory = vi.fn(async () => ({}));
  onHistoryCleared = vi.fn(async () => {});
  getSessionContext = vi.fn(async () => ({
    used: 42_000,
    window: 200_000,
    hard_cap: 180_000,
    threshold: 150_000,
    threshold_source: "automatic",
    estimated: true,
    status: "idle",
    source: "daemon" as const,
  }));
  compactSession = vi.fn(async () => ({ result: "Compacted 42k tokens" }));
  api = {
    setApprovalMode,
    clearHistory,
    getSessionContext,
    compactSession,
    getSessionMcp: vi.fn(async () => ({ servers: { local: { status: "connected" } } })),
    listMcpServers: vi.fn(async () => ({ servers: { local: {}, remote: {} } })),
  } as unknown as EngineApi;
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

async function mount() {
  await act(async () => {
    root.render(
      <TooltipProvider>
        <SessionPanel
          api={api}
          session={session}
          profiles={[]}
          pool={[]}
          onStatus={() => {}}
          onSessionUpdated={() => {}}
          onOpenSettings={() => {}}
          onHistoryCleared={onHistoryCleared}
          view="chat"
          onViewChange={() => {}}
          sheetOpen={false}
          onSheetOpenChange={() => {}}
        />
      </TooltipProvider>,
    );
  });
  await act(async () => {});
}

const button = (name: string) =>
  [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.getAttribute("aria-label") === name || item.textContent?.trim() === name);

describe("right panel rows (#2015)", () => {
  it("lists four approval modes inline and applies a pick through the engine", async () => {
    await mount();
    const approval = button("Approval mode: Default");
    expect(approval).toBeTruthy();
    await act(async () => approval!.click());
    expect(host.textContent).toContain("Confirm All");
    expect(host.textContent).toContain("Auto-Approve Edits");
    expect(host.textContent).toContain("Trust All");
    expect(host.querySelector('[aria-label="Approval modes"] [aria-pressed="true"]')?.textContent).toContain("Default");
    await act(async () => button("Trust All")!.click());
    expect(setApprovalMode).toHaveBeenCalledWith("s1", "trust_all");
    expect(host.querySelector('[aria-label="Approval modes"]')).toBeNull();
  });

  it("shows New Chat instead of Clear History and runs the existing clear-history action", async () => {
    await mount();
    expect(button("New Chat")).toBeTruthy();
    expect(host.textContent).not.toContain("Clear History");
    await act(async () => button("New Chat")!.click());
    const confirm = button("Start New Chat");
    if (confirm) await act(async () => confirm.click());
    expect(clearHistory).toHaveBeenCalledWith("s1");
    expect(onHistoryCleared).toHaveBeenCalledOnce();
  });

  it("loads real context usage and posts Compact Now", async () => {
    await mount();
    expect(getSessionContext).toHaveBeenCalledWith("s1");
    expect(host.textContent).toContain("42k / 200k");
    const context = button("Context: 42k / 200k");
    expect(context).toBeTruthy();
    await act(async () => context!.click());
    expect(host.textContent).toContain("150k");
    expect(host.textContent).toContain("automatic");
    expect(host.textContent).toContain("180k");
    await act(async () => button("Compact Now")!.click());
    expect(compactSession).toHaveBeenCalledWith("s1");
    expect(host.textContent).toContain("Compacted 42k tokens");
  });

  it("marks context unavailable when the daemon returns 409", async () => {
    getSessionContext.mockRejectedValueOnce(new ApiError("Session daemon is not running", 409, null));
    await mount();
    expect(host.textContent).toContain("Agent is not running");
    expect(host.querySelector('[aria-label="Context unavailable"]')).not.toBeNull();
  });
});
