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

describe("session panel approval design (#2015)", () => {
  it("highlights the context row while its card is open", async () => {
    await mount();
    const context = button("Context: 62k / 200k")!;
    await act(async () => context.click());
    expect(context.getAttribute("aria-expanded")).toBe("true");
    expect(context.classList.contains("bg-accent")).toBe(true);
    expect(context.classList.contains("text-accent-foreground")).toBe(true);
  });

  it("highlights the open approval toggle and marks Trust All amber", async () => {
    await mount({ ...session, approval_mode: "trust_all" } as Session);
    const approval = button("Approval mode: Trust All")!;
    await act(async () => approval.click());
    expect(approval.getAttribute("aria-expanded")).toBe("true");
    expect(approval.classList.contains("bg-accent")).toBe(true);
    expect(approval.classList.contains("text-accent-foreground")).toBe(true);
    expect(approval.querySelector("span")?.className).toContain("text-amber-500");
  });

  it("puts the current option check after its label and does not change the current mode", async () => {
    await mount();
    await act(async () => button("Approval mode: Default")!.click());
    const current = host.querySelector('[aria-label="Approval mode"] [aria-pressed="true"]')!;
    const label = current.querySelector("span")!;
    const check = current.querySelector("svg")!;
    expect(label.textContent).toBe("Default");
    expect(label.compareDocumentPosition(check) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(check.getAttribute("class")).toContain("text-highlight");
    await act(async () => (current as HTMLButtonElement).click());
    expect(setApprovalMode).not.toHaveBeenCalled();
    expect(host.querySelector('[aria-label="Approval mode"]')).toBeNull();
  });
});
