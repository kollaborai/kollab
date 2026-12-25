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
let setSpendLimit: ReturnType<typeof vi.fn>;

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
  setSpendLimit = vi.fn(async (_id: string, value: number | null) => ({ limit_usd: value, used_usd: 1.2, price_known: true, paused: false }));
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
            setSpendLimit,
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
    await act(async () => button("$20")!.click());
    expect(setSpendLimit).toHaveBeenCalledWith("s1", 20);
  });
  it("restricts unknown prices and hides unsupported sessions", async () => {
    await mount();
    expect(host.textContent).not.toContain("Spend Limit");
    await mount({ ...session, spend_limit: { limit_usd: 5, used_usd: 1, price_known: false, paused: true } } as Session);
    await act(async () => button("Spend Limit: No price known")!.click());
    expect(button("Off")).toBeTruthy();
    expect(button("$1")).toBeUndefined();
  });
  it.each([["Off", null], ["$1", 1], ["$5", 5], ["$20", 20]] as const)("sets %s", async (label, value) => {
    await mount({ ...session, spend_limit: { limit_usd: 7, used_usd: 1, price_known: true, paused: false } } as Session);
    await act(async () => button("Spend Limit: $1.00 of $7")!.click());
    expect(button("Other…")?.getAttribute("aria-pressed")).toBe("true");
    await act(async () => button(label)!.click());
    expect(setSpendLimit).toHaveBeenCalledWith("s1", value);
  });
  it("keeps an unpriced model with no limit closed", async () => {
    await mount({ ...session, spend_limit: { limit_usd: null, used_usd: 0, price_known: false, paused: false } } as Session);
    expect(button("Spend Limit: No price known")?.disabled).toBe(true);
  });
  it("validates custom dollars", async () => {
    await mount({ ...session, spend_limit: { limit_usd: null, used_usd: 0, price_known: true, paused: false } } as Session);
    await act(async () => button("Spend Limit: Off")!.click());
    await act(async () => button("Other…")!.click());
    const field = host.querySelector<HTMLInputElement>('input[aria-label="Whole dollars"]')!;
    expect((button("Set") as HTMLButtonElement).disabled).toBe(true);
    for (const value of ["0", "1001", "5.5"]) {
      await act(async () => { const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!; setter.call(field, value); field.dispatchEvent(new Event("input", { bubbles: true })); });
      expect((button("Set") as HTMLButtonElement).disabled).toBe(true);
    }
    await act(async () => { const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!; setter.call(field, "250"); field.dispatchEvent(new Event("input", { bubbles: true })); });
    await act(async () => button("Set")!.click());
    expect(setSpendLimit).toHaveBeenCalledWith("s1", 250);
  });
  it("restores the old limit after a failed request", async () => {
    setSpendLimit.mockRejectedValueOnce(new Error("refused"));
    await mount({ ...session, spend_limit: { limit_usd: 5, used_usd: 1.2, price_known: true, paused: false } } as Session);
    await act(async () => button("Spend Limit: $1.20 of $5")!.click());
    await act(async () => button("$1")!.click());
    expect(host.textContent).toContain("Couldn't change the limit. Try again.");
    expect(button("Spend Limit: $1.20 of $5")).toBeTruthy();
  });
});
