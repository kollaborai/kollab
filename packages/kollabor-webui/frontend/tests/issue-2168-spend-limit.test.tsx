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
let setApprovalMode: ReturnType<typeof vi.fn>;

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
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

async function mount(currentSession: Session = session) {
  await act(async () => {
    root.render(
      <TooltipProvider>
        <SessionPanel
          api={{
            setApprovalMode,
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
          } as unknown as EngineApi}
          session={currentSession}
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
  [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (item) => item.getAttribute("aria-label") === name || item.textContent?.trim() === name,
  );

describe("spend limit (#2168)", () => {
  it("shows the current amount and sends a new limit", async () => {
    await mount({ ...session, spend_limit: { limit_usd: 5, used_usd: 1.2, price_known: true, paused: false } } as Session);
    expect(host.textContent).toContain("$1.20 of $5");
    await act(async () => button("Spend Limit: $1.20 of $5")!.click());
    expect(host.textContent).toContain("Counted at API prices.");
  });
});
