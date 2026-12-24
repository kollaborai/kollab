// @vitest-environment jsdom
import { act, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { HaltedLine } from "@/components/shell/HaltedLine";

let host: HTMLDivElement;
let root: Root;
let rootUnmounted = false;
const originalHidden = Object.getOwnPropertyDescriptor(document, "hidden");

async function mount(element: ReactElement): Promise<void> {
  await act(async () => {
    root.render(element);
    await Promise.resolve();
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(document, "hidden", { configurable: true, value: false });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  rootUnmounted = false;
});

afterEach(() => {
  if (!rootUnmounted) act(() => root.unmount());
  host.remove();
  if (originalHidden) Object.defineProperty(document, "hidden", originalHidden);
  else Reflect.deleteProperty(document, "hidden");
  vi.useRealTimers();
});

describe("halted line polling", () => {
  it("does not fetch while the browser document is hidden", async () => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    const haltPanel = vi.fn(async () => ({}));
    await mount(<HaltedLine api={{ haltPanel } as unknown as EngineApi} folder="/w" onOpen={() => {}} />);

    expect(haltPanel).not.toHaveBeenCalled();
  });

  it("passes an abort signal and aborts the request when unmounted", async () => {
    let signal: AbortSignal | undefined;
    let resolve: (() => void) | undefined;
    const haltPanel = vi.fn(async (_folder: string, requestSignal?: AbortSignal) => {
      signal = requestSignal;
      await new Promise<void>((done) => { resolve = done; });
      return {};
    });
    await mount(<HaltedLine api={{ haltPanel } as unknown as EngineApi} folder="/w" onOpen={() => {}} />);
    expect(signal).toBeInstanceOf(AbortSignal);

    act(() => root.unmount());
    rootUnmounted = true;
    expect(signal?.aborted).toBe(true);
    resolve?.();
  });

  it("waits for a slow request before starting another poll", async () => {
    vi.useFakeTimers();
    let resolve: (() => void) | undefined;
    const haltPanel = vi.fn(() => new Promise((done) => { resolve = () => done({}); }));
    await mount(<HaltedLine api={{ haltPanel } as unknown as EngineApi} folder="/w" onOpen={() => {}} />);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(haltPanel).toHaveBeenCalledTimes(1);
    resolve?.();
  });
});
