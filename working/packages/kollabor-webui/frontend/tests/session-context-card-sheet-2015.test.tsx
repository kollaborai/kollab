// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type EngineApi, type Session } from "@/api";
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

beforeEach(() => {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  api = {
    setApprovalMode: vi.fn(async (_id: string, mode: string) => ({ mode })),
    clearHistory: vi.fn(async () => ({})),
    getSessionContext: vi.fn(async () => ({
      used: 62_000,
      window: 200_000,
      hard_cap: 200_000,
      threshold: 150_000,
      threshold_source: "automatic",
      estimated: true,
      status: "idle",
      source: "daemon" as const,
    })),
    compactSession: vi.fn(async () => ({ result: "Compacted" })),
    getSessionMcp: vi.fn(async () => ({ servers: { local: { status: "connected" } } })),
    listMcpServers: vi.fn(async () => ({ servers: { local: {}, remote: {} } })),
  } as unknown as EngineApi;
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

async function mount(mobile: boolean) {
  window.matchMedia = (() => ({
    matches: mobile,
    media: "",
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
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
          onHistoryCleared={async () => {}}
          view="chat"
          onViewChange={() => {}}
          sheetOpen
          onSheetOpenChange={() => {}}
        />
      </TooltipProvider>,
    );
  });
  await act(async () => {});
  const contextButton = document.querySelector<HTMLButtonElement>('[aria-label="Context: 62k / 200k"]');
  expect(contextButton).toBeTruthy();
  await act(async () => contextButton!.click());
  return document.querySelector<HTMLElement>('[aria-label="Context"]');
}

describe("context card surface by placement (#2015)", () => {
  it("uses the accent wrapper without a shadow in the open mobile sheet", async () => {
    const card = await mount(true);
    expect(card?.classList.contains("bg-sidebar-accent")).toBe(true);
    expect(card?.classList.contains("shadow-lg")).toBe(false);
  });

  it("keeps the sidebar surface and shadow in the open wide panel", async () => {
    const card = await mount(false);
    expect(card?.classList.contains("bg-sidebar")).toBe(true);
    expect(card?.classList.contains("shadow-lg")).toBe(true);
  });
});
