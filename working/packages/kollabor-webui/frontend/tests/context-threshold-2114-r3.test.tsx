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

// A hard limit that is not a multiple of the 5k step.
const context = (overrides: Partial<SessionContext> = {}): SessionContext => ({
  used: 62_000,
  window: 200_000,
  hard_cap: 196_000,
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
    current = context({ threshold: tokens ?? 150_000, threshold_source: "session" });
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

async function press(thumb: HTMLElement, key: string) {
  await act(async () =>
    thumb.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true })),
  );
}

function pointer(name: string, x: number) {
  const event = new Event(name, { bubbles: true });
  Object.defineProperties(event, {
    clientX: { value: x },
    pointerId: { value: 1 },
  });
  return event;
}

describe("context threshold hard limit off the 5k grid (#2114)", () => {
  it("End moves to the hard limit itself and saves it", async () => {
    const thumb = await mount();
    expect(thumb?.getAttribute("aria-valuemax")).toBe("196000");
    vi.useFakeTimers();
    await press(thumb!, "End");
    expect(thumb?.getAttribute("aria-valuenow")).toBe("196000");
    await act(async () => vi.advanceTimersByTime(400));
    expect(setContextThreshold).toHaveBeenLastCalledWith("s1", 196_000, "session");
  });

  it("a step up from the last 5k step stops on the hard limit", async () => {
    current = context({ threshold: 195_000 });
    const thumb = await mount();
    vi.useFakeTimers();
    await press(thumb!, "ArrowRight");
    expect(thumb?.getAttribute("aria-valuenow")).toBe("196000");
    await act(async () => vi.advanceTimersByTime(400));
    expect(setContextThreshold).toHaveBeenLastCalledWith("s1", 196_000, "session");
  });

  it("a pointer released at the hard limit's spot saves the hard limit", async () => {
    const thumb = await mount();
    const bar = thumb?.parentElement;
    Object.defineProperty(bar, "getBoundingClientRect", {
      value: () => ({ left: 0, width: 200, right: 200, top: 0, bottom: 12, height: 12, x: 0, y: 0, toJSON: () => ({}) }),
    });
    Object.defineProperty(bar, "setPointerCapture", { value: () => {} });
    Object.defineProperty(bar, "hasPointerCapture", { value: () => true });
    await act(async () => bar!.dispatchEvent(pointer("pointerdown", 196)));
    await act(async () => bar!.dispatchEvent(pointer("pointerup", 196)));
    expect(setContextThreshold).toHaveBeenLastCalledWith("s1", 196_000, "session");
  });

  it("Home still lands on the floor and steps below the top still snap to 5k", async () => {
    current = context({ threshold: 196_000, threshold_source: "session" });
    const thumb = await mount();
    vi.useFakeTimers();
    await press(thumb!, "ArrowLeft");
    expect(thumb?.getAttribute("aria-valuenow")).toBe("190000");
    await press(thumb!, "Home");
    expect(thumb?.getAttribute("aria-valuenow")).toBe("40000");
  });
});
