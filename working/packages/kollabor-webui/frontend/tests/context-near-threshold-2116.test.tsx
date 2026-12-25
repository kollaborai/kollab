// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { EngineApi, SessionContext } from "@/api";
import { SessionContextMeter } from "@/components/shell/SessionContextMeter";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;
let current: SessionContext;

const context = (overrides: Partial<SessionContext> = {}): SessionContext => ({
  used: 50_000,
  window: 120_000,
  hard_cap: 120_000,
  threshold: 96_000,
  threshold_source: "session",
  estimated: false,
  status: "idle",
  source: "daemon",
  enabled: true,
  ...overrides,
});

beforeEach(() => {
  current = context();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

async function mount() {
  const api = {
    getSessionContext: async () => current,
  } as unknown as EngineApi;
  await act(async () => {
    root.render(<SessionContextMeter api={api} sessionId="s1" />);
  });
  await act(async () => {});
  const row = host.querySelector<HTMLButtonElement>(
    'button[aria-controls="session-context-card"]',
  );
  await act(async () => row?.click());
}

function fillClasses() {
  const rowFill = host.querySelector<HTMLElement>(
    'button[aria-controls="session-context-card"] [aria-hidden="true"] > span',
  );
  const cardFill = host.querySelector<HTMLElement>(
    "#session-context-card > div.relative > div.absolute.left-0",
  );
  return [rowFill?.classList, cardFill?.classList] as const;
}

function compactButton() {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find(
    (button) => button.textContent?.trim() === "Compact Now",
  );
}

function warning() {
  return [...host.querySelectorAll<HTMLElement>('[role="status"]')].find(
    (item) => item.textContent?.trim() === "Compacts before the next message",
  );
}

describe("context card near-threshold state (#2116)", () => {
  it.each([
    [86_400, true],
    [86_399, false],
    [100_000, true],
  ])("styles row and card fills for used=%i", async (used, near) => {
    current = context({ used });
    await mount();
    const [rowFill, cardFill] = fillClasses();
    expect(rowFill).toBeTruthy();
    expect(cardFill).toBeTruthy();
    for (const fill of [rowFill, cardFill]) {
      expect(fill?.contains("bg-amber-500")).toBe(near);
      expect(fill?.contains("bg-highlight")).toBe(!near);
    }
    expect(compactButton()?.dataset.variant).toBe(near ? "default" : "secondary");
  });

  it("uses the hard-limit-clamped threshold for a stored threshold above the limit", async () => {
    current = context({ used: 90_000, hard_cap: 100_000, threshold: 110_000 });
    await mount();
    const [rowFill, cardFill] = fillClasses();
    expect(rowFill?.contains("bg-amber-500")).toBe(true);
    expect(cardFill?.contains("bg-amber-500")).toBe(true);
    expect(compactButton()?.dataset.variant).toBe("default");
  });

  it("shows the warning only for staged compaction at or above the threshold", async () => {
    for (const [used, status, shown] of [
      [96_000, "ready_to_retry", true],
      [100_000, "ready_to_retry", true],
      [100_000, "idle", false],
      [100_000, "paused", false],
      [100_000, "compacting", false],
      [95_999, "ready_to_retry", false],
    ] as const) {
      current = context({ used, status });
      await mount();
      expect(Boolean(warning())).toBe(shown);
      if (shown) {
        const controls = host.querySelector('[aria-label="Threshold scope"]')!;
        const reset = [...host.querySelectorAll("button")].find((button) =>
          button.textContent?.includes("Reset To Automatic"),
        )!;
        expect(controls.compareDocumentPosition(warning()!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(reset.compareDocumentPosition(warning()!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(warning()?.nextElementSibling).toBe(compactButton());
      }
      await act(async () => root.render(<></>));
    }
  });

  it("does not use the fallback marker as a real threshold for ACP", async () => {
    current = context({ used: 100_000, threshold: null, threshold_source: null, source: "acp" });
    await mount();
    const [rowFill, cardFill] = fillClasses();
    expect(rowFill?.contains("bg-amber-500")).toBe(false);
    expect(rowFill?.contains("bg-highlight")).toBe(true);
    expect(cardFill?.contains("bg-amber-500")).toBe(false);
    expect(cardFill?.contains("bg-highlight")).toBe(true);
    expect(compactButton()?.dataset.variant).toBe("secondary");
    expect(warning()).toBeUndefined();
  });

  it.each([
    { used: null, window: 120_000 },
    { used: 100_000, window: null },
  ])("keeps unavailable $used/$window context from showing the warning", async (values) => {
    current = context({ ...values, status: "ready_to_retry" });
    await mount();
    expect(warning()).toBeUndefined();
    expect(compactButton()).toBeUndefined();
  });
});
