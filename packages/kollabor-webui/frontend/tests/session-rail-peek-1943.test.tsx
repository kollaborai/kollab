import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { JSDOM } from "jsdom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FoldedRail } from "@/components/shell/SessionPanel";

class ResizeObserverStub {
  observe() {}
  disconnect() {}
  unobserve() {}
}

describe("issue #1943: folded session rail peek", () => {
  let dom: JSDOM;
  let root: Root;
  let container: HTMLDivElement;

  beforeEach(() => {
    vi.useFakeTimers();
    dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://localhost" });
    Object.assign(globalThis, {
      window: dom.window,
      document: dom.window.document,
      Element: dom.window.Element,
      HTMLElement: dom.window.HTMLElement,
      ResizeObserver: ResizeObserverStub,
      IS_REACT_ACT_ENVIRONMENT: true,
    });
    container = document.createElement("div");
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    dom.window.close();
    vi.useRealTimers();
  });

  it("opens near the rail after 60 ms, animates measured dimensions, then closes after 250 ms", async () => {
    await act(async () => root.render(
      <FoldedRail rail={<button>Rail action</button>} panel={<div>Full session controls</div>} />,
    ));
    const panel = container.querySelector('[aria-label="Session Controls"]') as HTMLElement;
    panel.getBoundingClientRect = () => ({
      x: 100, y: 100, left: 100, top: 100, right: 140, bottom: 280,
      width: 40, height: 180, toJSON: () => ({}),
    });

    await act(async () => {
      window.dispatchEvent(new window.PointerEvent("pointermove", { clientX: 90, clientY: 120, pointerType: "mouse" }));
      await vi.advanceTimersByTimeAsync(59);
    });
    expect(panel.dataset.peek).toBe("false");
    await act(async () => vi.advanceTimersByTimeAsync(1));
    expect(panel.dataset.peek).toBe("true");
    expect(panel.style.width).toBe("15rem");
    expect(panel.style.height).not.toBe("");
    expect(container.textContent).toContain("Full session controls");

    await act(async () => {
      window.dispatchEvent(new window.PointerEvent("pointermove", { clientX: 500, clientY: 120, pointerType: "mouse" }));
      await vi.advanceTimersByTimeAsync(249);
    });
    expect(panel.dataset.peek).toBe("true");
    await act(async () => vi.advanceTimersByTimeAsync(1));
    expect(panel.dataset.peek).toBe("false");
    expect(container.textContent).toContain("Full session controls");
    await act(async () => vi.advanceTimersByTimeAsync(300));
    expect(container.textContent).not.toContain("Full session controls");
  });
});
