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
  setContextThreshold = vi.fn(
    async (_id: string, tokens: number | null, scope: string) => {
      current = context({
        threshold: tokens ?? 150_000,
        threshold_source:
          scope === "session"
            ? "session"
            : tokens === null
              ? "config"
              : "loadout",
      });
      return current;
    },
  );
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

describe("context threshold control (#2114)", () => {
  it("exposes the slider range, current marker, and stored values above the hard limit", async () => {
    current = context({ threshold: 250_000, threshold_source: "config" });
    const slider = await mount();
    expect(slider?.getAttribute("aria-label")).toBe("Compaction threshold");
    expect(slider?.getAttribute("aria-valuemin")).toBe("40000");
    expect(slider?.getAttribute("aria-valuemax")).toBe("180000");
    expect(slider?.getAttribute("aria-valuenow")).toBe("180000");
  });

  it("saves a pointer drag once on release and presents the scope and reset controls", async () => {
    const slider = await mount();
    expect(slider).toBeTruthy();
    Object.defineProperty(slider, "getBoundingClientRect", {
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
    Object.defineProperty(slider, "setPointerCapture", { value: () => {} });
    Object.defineProperty(slider, "hasPointerCapture", { value: () => true });
    const pointer = (name: string, x: number) => {
      const event = new Event(name, { bubbles: true });
      Object.defineProperties(event, {
        clientX: { value: x },
        pointerId: { value: 1 },
      });
      return event;
    };
    await act(async () => slider!.dispatchEvent(pointer("pointerdown", 100)));
    expect(setContextThreshold).not.toHaveBeenCalled();
    await act(async () => slider!.dispatchEvent(pointer("pointerup", 100)));
    expect(setContextThreshold).toHaveBeenCalledTimes(1);
    expect(setContextThreshold).toHaveBeenLastCalledWith(
      "s1",
      100_000,
      "session",
    );
    expect(host.textContent).toContain("This Agent");
    expect(host.textContent).toContain("Loadout");
    expect(host.textContent).toContain("Reset To Automatic");
  });

  it("snaps keyboard changes, respects the floor and hard limit, and debounces saves", async () => {
    vi.useFakeTimers();
    const slider = await mount();
    await act(async () =>
      slider!.dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
      ),
    );
    expect(slider?.getAttribute("aria-valuenow")).toBe("155000");
    for (const [key, shiftKey, expected] of [
      ["ArrowUp", false, "160000"],
      ["ArrowUp", true, "180000"],
      ["End", false, "180000"],
      ["Home", false, "40000"],
      ["PageUp", false, "65000"],
      ["PageDown", false, "40000"],
      ["ArrowLeft", false, "40000"],
      ["ArrowDown", false, "40000"],
    ] as const) {
      await act(async () =>
        slider!.dispatchEvent(
          new KeyboardEvent("keydown", { key, shiftKey, bubbles: true }),
        ),
      );
      expect(slider?.getAttribute("aria-valuenow")).toBe(expected);
    }
    await act(async () => vi.advanceTimersByTime(399));
    expect(setContextThreshold).not.toHaveBeenCalled();
    await act(async () => vi.advanceTimersByTime(1));
    expect(setContextThreshold).toHaveBeenCalledTimes(1);
  });

  it("switches scope by saving the shown value and reset sends null for that scope", async () => {
    const slider = await mount();
    await act(async () =>
      slider!.dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
      ),
    );
    const loadout = [...host.querySelectorAll("button")].find(
      (item) => item.textContent === "Loadout",
    );
    await act(async () => loadout?.click());
    await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
    expect(setContextThreshold).toHaveBeenLastCalledWith(
      "s1",
      155_000,
      "loadout",
    );
    const reset = [...host.querySelectorAll("button")].find((item) =>
      item.textContent?.includes("Reset To Automatic"),
    );
    await act(async () => reset?.click());
    expect(setContextThreshold).toHaveBeenLastCalledWith("s1", null, "loadout");
  });

  it("rolls back and shows an engine error, and keeps controls for stored overrides", async () => {
    current = context({ threshold_source: "loadout" });
    setContextThreshold.mockRejectedValueOnce(
      new Error("Loadout threshold save failed"),
    );
    const slider = await mount();
    expect(host.textContent).toContain("Reset To Automatic");
    await act(async () =>
      slider!.dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
      ),
    );
    await act(async () => new Promise((resolve) => setTimeout(resolve, 450)));
    expect(host.textContent).toContain("Loadout threshold save failed");
    expect(slider?.getAttribute("aria-valuenow")).toBe("150000");
  });

  it("returns to This Agent when the Loadout scope cannot be saved", async () => {
    current = context({ threshold_source: "session" });
    setContextThreshold.mockRejectedValueOnce(new Error("No active loadout"));
    await mount();
    const loadout = [...host.querySelectorAll("button")].find((item) =>
      item.textContent?.includes("Loadout"),
    );
    await act(async () => {
      loadout?.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const thisAgent = [...host.querySelectorAll("button")].find((item) =>
      item.textContent?.includes("This Agent"),
    );
    expect(thisAgent?.getAttribute("aria-pressed")).toBe("true");
    expect(host.textContent).toContain("No active loadout");
  });

  it("runs overlapping saves in order and leaves the last response visible", async () => {
    vi.useFakeTimers();
    let resolveFirst!: (value: SessionContext) => void;
    let resolveSecond!: (value: SessionContext) => void;
    setContextThreshold.mockImplementation(
      (_id: string, tokens: number | null) =>
        new Promise((resolve) => {
          if (tokens === 100_000) resolveFirst = resolve;
          else resolveSecond = resolve;
        }),
    );
    const slider = await mount();
    Object.defineProperty(slider, "getBoundingClientRect", {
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
    Object.defineProperty(slider, "setPointerCapture", { value: () => {} });
    Object.defineProperty(slider, "hasPointerCapture", { value: () => true });
    const pointer = (name: string) => {
      const event = new Event(name, { bubbles: true });
      Object.defineProperties(event, {
        clientX: { value: 100 },
        pointerId: { value: 1 },
      });
      return event;
    };
    await act(async () => slider!.dispatchEvent(pointer("pointerdown")));
    await act(async () => slider!.dispatchEvent(pointer("pointerup")));
    await act(async () => Promise.resolve());
    expect(setContextThreshold).toHaveBeenCalledTimes(1);

    await act(async () =>
      slider!.dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
      ),
    );
    await act(async () => vi.advanceTimersByTime(400));
    expect(setContextThreshold).toHaveBeenCalledTimes(1);
    await act(async () =>
      resolveFirst(
        context({ threshold: 100_000, threshold_source: "session" }),
      ),
    );
    await act(async () => Promise.resolve());
    expect(setContextThreshold).toHaveBeenCalledTimes(2);
    expect(setContextThreshold).toHaveBeenLastCalledWith(
      "s1",
      105_000,
      "session",
    );
    await act(async () =>
      resolveSecond(
        context({ threshold: 105_000, threshold_source: "session" }),
      ),
    );
    expect(slider?.getAttribute("aria-valuenow")).toBe("105000");
  });

  it("disables editing for unknown windows, ACP, and disabled automatic compaction", async () => {
    for (const value of [
      context({ window: null }),
      context({ source: "acp", threshold_source: null }),
      context({ enabled: false }),
    ]) {
      current = value;
      const slider = await mount();
      expect(slider?.getAttribute("aria-disabled")).toBe("true");
      act(() => root.unmount());
      root = createRoot(host);
    }
  });
});
