// @vitest-environment jsdom
// The most an agent may spend in one chat (#2168): the row in Session Controls and the notice when it paused there.
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, Session, SpendLimit } from "@/api";
import { SessionPanel } from "@/components/shell/SessionPanel";
import { SpendLimitNotice } from "@/components/shell/SpendLimit";
import { TooltipProvider } from "@/components/ui/tooltip";
import { refreshesSessionData } from "@/session-refresh-events";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const FIVE: SpendLimit = { limit_usd: 5, used_usd: 1.2, price_known: true, paused: false };
let host: HTMLDivElement;
let root: Root;
let ask: ReturnType<typeof vi.fn<(limitUsd: number | null) => Promise<void>>>;

beforeEach(() => {
  window.matchMedia = (() => ({
    matches: false, media: "", onchange: null, addEventListener: () => {}, removeEventListener: () => {},
    addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  ask = vi.fn(async () => {});
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

const api = {
  getSessionContext: async () => ({ used: 1, window: 2, hard_cap: 2, threshold: 1, threshold_source: "automatic", estimated: true, status: "idle", source: "daemon" }),
  getSessionMcp: async () => ({ servers: {} }),
  listMcpServers: async () => ({ servers: {} }),
} as unknown as EngineApi;

/** The panel of one chat whose agent answers a new limit the way the engine does. */
function Panel({ start, signal }: { start: SpendLimit | null; signal: number }) {
  const [spend, setSpend] = useState(start);
  const session = { session_id: "s1", name: "chat", identity: "lapis", workspace: "/work", approval_mode: "default", spend_limit: spend } as Session;
  return (
    <TooltipProvider>
      <SessionPanel
        api={api} session={session} profiles={[]} pool={[]} view="chat" sheetOpen={false} spendOpenSignal={signal}
        onSpendLimit={async (limitUsd) => { await ask(limitUsd); setSpend({ ...spend!, limit_usd: limitUsd }); }}
        onStatus={() => {}} onSessionUpdated={() => {}} onOpenSettings={() => {}} onHistoryCleared={async () => {}} onViewChange={() => {}} onSheetOpenChange={() => {}}
      />
    </TooltipProvider>
  );
}

const show = (start: SpendLimit | null, signal = 0) => act(async () => root.render(<Panel start={start} signal={signal} />));
const button = (name: string) =>
  [...host.querySelectorAll("button")].find((item) => item.getAttribute("aria-label") === name || item.textContent?.trim() === name);
const click = (name: string) => act(async () => button(name)!.click());
const type = (value: string) => act(async () => {
  const field = host.querySelector<HTMLInputElement>('input[aria-label="Limit in whole dollars from 1 to 1000"]')!;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, value);
  field.dispatchEvent(new Event("input", { bubbles: true }));
});

describe("the row in Session Controls", () => {
  it("is not there for an agent that has no limits", async () => {
    await show(null);
    expect(host.textContent).not.toContain("Spend Limit");
  });

  it.each<[string, SpendLimit]>([
    ["Off", { ...FIVE, limit_usd: null }],
    ["$1.20 of $5", FIVE],
    ["$5.12 of $5", { ...FIVE, used_usd: 5.1234, paused: true }],
    ["No price known", { ...FIVE, price_known: false }],
  ])("says %s", async (label, spend) => {
    await show(spend);
    expect(button(`Spend limit: ${label}`)?.textContent).toBe(`Spend Limit${label}`);
  });

  it.each([["Off", null], ["$1", 1], ["$20", 20]] as const)("sets %s and closes the choices", async (label, value) => {
    await show(FIVE);
    await click("Spend limit: $1.20 of $5");
    expect(button("$5")?.getAttribute("aria-pressed")).toBe("true");
    expect(host.textContent).toContain("Counted at API prices.");
    await click(label);
    expect(ask.mock.calls).toEqual([[value]]);
    expect(button(value === null ? "Spend limit: Off" : `Spend limit: $1.20 of $${value}`)?.getAttribute("aria-expanded")).toBe("false");
  });

  it("asks for nothing when the limit in use is chosen again", async () => {
    await show(FIVE);
    await click("Spend limit: $1.20 of $5");
    await click("$5");
    expect(ask).not.toHaveBeenCalled();
  });

  it("takes any whole amount from 1 to 1000", async () => {
    await show(FIVE);
    await click("Spend limit: $1.20 of $5");
    await click("Other…");
    for (const wrong of ["", "0", "1001", "5.5", "-3", "1e2", "ten"]) {
      await type(wrong);
      expect(button("Set")!.disabled, wrong).toBe(true);
    }
    await type("250");
    await act(async () => host.querySelector("form")!.requestSubmit());
    expect(ask.mock.calls).toEqual([[250]]);
    await click("Spend limit: $1.20 of $250");
    expect(button("Other…")?.getAttribute("aria-pressed")).toBe("true");
    await click("Other…");
    expect(host.querySelector("input")!.value).toBe("250");
  });

  it("shows the new choice at once, and the old one again when the agent refuses", async () => {
    let refuse = () => {};
    ask.mockImplementationOnce(() => new Promise((_, reject) => { refuse = () => reject(new Error("no")); }));
    await show(FIVE);
    await click("Spend limit: $1.20 of $5");
    await click("$20");
    expect(button("Spend limit: $1.20 of $20")!.disabled).toBe(true);
    await act(async () => refuse());
    expect(button("Spend limit: $1.20 of $5")!.disabled).toBe(false);
    expect(host.querySelector('[role="alert"]')?.textContent).toBe("Couldn't change the limit. Try again.");
  });

  it("offers only Off when the model has no price, and nothing without a limit", async () => {
    await show({ ...FIVE, price_known: false, paused: true });
    await click("Spend limit: No price known");
    expect([button("Off"), button("$1"), button("Other…")].map(Boolean)).toEqual([true, false, false]);
    await click("Off");
    expect(ask.mock.calls).toEqual([[null]]);
    expect(button("Spend limit: No price known")!.disabled).toBe(true);
  });

  it("opens its choices when the notice asks for them, once for each press", async () => {
    await show(FIVE);
    await show(FIVE, 1);
    expect(button("Spend limit: $1.20 of $5")?.getAttribute("aria-expanded")).toBe("true");
    await click("Spend limit: $1.20 of $5");
    await show(FIVE, 1);
    expect(button("Spend limit: $1.20 of $5")?.getAttribute("aria-expanded")).toBe("false");
    await show(FIVE, 2);
    expect(button("Spend limit: $1.20 of $5")?.getAttribute("aria-expanded")).toBe("true");
  });
});

it("reloads the chats as soon as an agent says what it spent", () => {
  expect(refreshesSessionData("spend_limit")).toBe(true);
});

describe("the notice above the message box", () => {
  const raise = vi.fn();
  const notice = (spend: SpendLimit) =>
    act(async () => root.render(<SpendLimitNotice spend={spend} agent="Lapis" onRaise={raise} onChange={ask} />));

  it("names the limit and leads to the choices", async () => {
    await notice({ ...FIVE, used_usd: 5.1, paused: true });
    expect(host.querySelector('[role="status"]')?.textContent).toBe("Lapis paused at its $5 limit.Raise Limit");
    await click("Raise Limit");
    expect(raise).toHaveBeenCalledOnce();
    expect(ask).not.toHaveBeenCalled();
  });

  it("turns the limit off for a model without a price, and says when that failed", async () => {
    ask.mockRejectedValueOnce(new Error("no"));
    await notice({ ...FIVE, price_known: false, paused: true });
    expect(host.textContent).toContain("Lapis paused. Kollab doesn't know what this model costs.");
    await click("Turn Off Limit");
    expect(host.textContent).toContain("Couldn't change the limit. Try again.");
    await click("Turn Off Limit");
    expect(ask.mock.calls).toEqual([[null], [null]]);
    expect(host.textContent).not.toContain("Couldn't");
  });
});
