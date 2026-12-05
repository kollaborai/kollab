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
          onHistoryCleared={async () => {}}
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
  [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    item.getAttribute("aria-label") === name || item.textContent?.trim() === name,
  );

describe("session panel context design (#2015)", () => {
  it("shows the context percent in its row and the real context card details", async () => {
    await mount();
    expect(button("Context: 62k / 200k")).toBeTruthy();
    const contextRow = button("Context: 62k / 200k")!;
    expect(contextRow.textContent).toContain("31%");
    await act(async () => contextRow.click());

    const card = host.querySelector('[aria-label="Context"]');
    expect(card?.textContent).toContain("62k / 200k · 31%");
    expect(card?.textContent).toContain("Compacts at 150k");
    expect(card?.textContent).toContain("200k hard limit");
    expect(card?.textContent).toContain("Automatic: 75% of the window");
    expect(button("Compact Now")).toBeTruthy();
  });

  it("marks the current approval mode with a check and leaves other rows icon-free", async () => {
    await mount();
    await act(async () => button("Approval mode: Default")!.click());
    const options = host.querySelector('[aria-label="Approval modes"]');
    const current = options?.querySelector('[aria-pressed="true"]');
    const other = [...(options?.querySelectorAll('[aria-pressed="false"]') ?? [])];
    expect(current?.textContent).toContain("Default");
    expect(current?.querySelector("svg")).not.toBeNull();
    expect(other).toHaveLength(3);
    expect(other.every((option) => !option.querySelector("svg"))).toBe(true);
  });
});
