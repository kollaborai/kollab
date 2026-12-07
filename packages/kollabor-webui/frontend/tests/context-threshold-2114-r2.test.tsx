// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, SessionContext } from "@/api";
import { SessionContextMeter } from "@/components/shell/SessionContextMeter";

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;
let api: EngineApi;
let current: SessionContext;
let setContextThreshold: ReturnType<typeof vi.fn>;

const context = (overrides: Partial<SessionContext> = {}): SessionContext => ({
  used: 62_000,
  window: 200_000,
  hard_cap: 180_000,
  threshold: 150_000,
  threshold_source: "automatic",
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
  setContextThreshold = vi.fn(async (_id: string, tokens: number | null) => {
    current = context({ threshold: tokens ?? 150_000 });
    return current;
  });
  api = {
    getSessionContext: vi.fn(async () => current),
    compactSession: vi.fn(async () => ({ result: "Compacted" })),
    setContextThreshold,
  } as unknown as EngineApi;
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

async function mount() {
  await act(async () => {
    root.render(<SessionContextMeter api={api} sessionId="s1" />);
  });
  await act(async () => {});
  const button = [...host.querySelectorAll("button")].find((item) =>
    item.textContent?.includes("Context"),
  );
  await act(async () => button?.click());
  return host.querySelector<HTMLElement>('[role="slider"]');
}

function pointer(name: string, x: number) {
  const event = new Event(name, { bubbles: true });
  Object.defineProperties(event, {
    clientX: { value: x },
    pointerId: { value: 1 },
  });
  return event;
}

describe("context threshold round 2 (#2114)", () => {
  it("keeps an unknown window unavailable and does not open the card", async () => {
    current = context({ window: null });
    await mount();
    expect(host.textContent).toContain("Context usage is unavailable");
    expect(host.querySelector("#session-context-card")).toBeNull();
  });

  it("places the keyboard slider thumb inside a non-slider draggable bar", async () => {
    const thumb = await mount();
    expect(thumb).toBeTruthy();
    const bar = thumb?.parentElement;
    expect(bar).toBeTruthy();
    expect(bar?.getAttribute("role")).toBeNull();
    expect(bar?.className).toContain("h-3");
    expect(thumb?.className).toContain("size-11");
    expect(thumb?.className).toContain("cursor-ew-resize");
    expect(thumb?.className).toContain(
      "focus-visible:ring-2 focus-visible:ring-highlight/50",
    );
    expect(thumb?.querySelector("span")?.className).toContain(
      "h-6 w-1 rounded-full bg-foreground shadow-sm",
    );
    expect(thumb?.getAttribute("aria-valuemin")).toBe("40000");
    expect(thumb?.getAttribute("aria-valuemax")).toBe("180000");
    expect(thumb?.getAttribute("aria-valuenow")).toBe("150000");

    vi.useFakeTimers();
    await act(async () =>
      thumb!.dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
      ),
    );
    expect(thumb?.getAttribute("aria-valuenow")).toBe("155000");
    await act(async () => vi.advanceTimersByTime(400));
    expect(setContextThreshold).toHaveBeenCalledTimes(1);
    expect(setContextThreshold).toHaveBeenLastCalledWith("s1", 155_000, "session");
  });

  it("saves a pointer drag on the bar once when the pointer is released", async () => {
    const thumb = await mount();
    const bar = thumb?.parentElement;
    Object.defineProperty(bar, "getBoundingClientRect", {
      value: () => ({
        left: 0,
        width: 200,
        right: 200,
        top: 0,
        bottom: 12,
        height: 12,
        x: 0,
        y: 0,
        toJSON: () => ({}),
      }),
    });
    Object.defineProperty(bar, "setPointerCapture", { value: () => {} });
    Object.defineProperty(bar, "hasPointerCapture", { value: () => true });
    await act(async () => bar!.dispatchEvent(pointer("pointerdown", 100)));
    expect(setContextThreshold).not.toHaveBeenCalled();
    await act(async () => bar!.dispatchEvent(pointer("pointerup", 100)));
    expect(setContextThreshold).toHaveBeenCalledTimes(1);
    expect(setContextThreshold).toHaveBeenLastCalledWith("s1", 100_000, "session");
  });

  it("uses the design's scope and reset button classes", async () => {
    current = context({ threshold_source: "session" });
    await mount();
    const thisAgent = [...host.querySelectorAll("button")].find(
      (item) => item.textContent === "This Agent",
    );
    const loadout = [...host.querySelectorAll("button")].find(
      (item) => item.textContent === "Loadout",
    );
    const reset = [...host.querySelectorAll("button")].find((item) =>
      item.textContent?.includes("Reset To Automatic"),
    );
    for (const button of [thisAgent, loadout]) {
      expect(button?.className).toContain("min-h-6");
      expect(button?.className).toContain("px-2");
      expect(button?.className).toContain("text-[10px]");
    }
    expect(reset?.className).toContain("h-6");
    expect(reset?.className).toContain("px-2");
    expect(reset?.className).toContain("text-[10px]");
    expect(reset?.querySelector("svg")?.className.baseVal).toContain("size-3");
    expect(reset?.parentElement?.className).toContain("gap-1.5");
  });

  it("marks a non-editable thumb disabled and removes it from tab order", async () => {
    current = context({ enabled: false });
    const thumb = await mount();
    expect(thumb?.getAttribute("aria-disabled")).toBe("true");
    expect(thumb?.getAttribute("tabindex")).toBe("-1");
  });
});
