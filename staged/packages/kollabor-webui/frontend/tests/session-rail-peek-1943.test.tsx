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
  let unmounted = false;

  beforeEach(() => {
    vi.useFakeTimers();
    unmounted = false;
    dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://localhost" });
    Object.assign(globalThis, {
      window: dom.window,
      document: dom.window.document,
      Element: dom.window.Element,
      HTMLElement: dom.window.HTMLElement,
      ResizeObserver: ResizeObserverStub,
      IS_REACT_ACT_ENVIRONMENT: true,
    });
    Object.defineProperty(dom.window.HTMLElement.prototype, "scrollHeight", {
      configurable: true,
      get() {
        return this.classList.contains("w-60") ? 360 : 180;
      },
    });
    container = document.createElement("div");
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(async () => {
    if (!unmounted) await act(async () => root.unmount());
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
    expect(container.textContent).not.toContain("Full session controls");

    await act(async () => {
      window.dispatchEvent(new window.PointerEvent("pointermove", { clientX: 90, clientY: 120, pointerType: "mouse" }));
      await vi.advanceTimersByTimeAsync(59);
    });
    expect(panel.dataset.peek).toBe("false");
    await act(async () => vi.advanceTimersByTimeAsync(1));
    expect(panel.dataset.peek).toBe("true");
    expect(panel.style.width).toBe("15rem");
    expect(panel.style.height).toBe("360px");
    expect(panel.className).toContain("max-h-[calc(100svh-1rem)]");
    expect(container.textContent).toContain("Full session controls");

    await act(async () => {
      window.dispatchEvent(new window.PointerEvent("pointermove", { clientX: 500, clientY: 120, pointerType: "mouse" }));
      await vi.advanceTimersByTimeAsync(249);
    });
    expect(panel.dataset.peek).toBe("true");
    await act(async () => vi.advanceTimersByTimeAsync(1));
    expect(panel.dataset.peek).toBe("false");
    expect(panel.style.height).toBe("180px");
    expect(container.textContent).toContain("Full session controls");
    await act(async () => vi.advanceTimersByTimeAsync(300));
    expect(container.textContent).not.toContain("Full session controls");
  });

  it("keeps a peek open over a popover, ignores touch hover, opens for focus, and removes its pointer listener", async () => {
    const addListener = vi.spyOn(window, "addEventListener");
    const removeListener = vi.spyOn(window, "removeEventListener");
    await act(async () => root.render(
      <FoldedRail rail={<button>Rail action</button>} panel={<div>Full session controls</div>} />,
    ));
    const panel = container.querySelector('[aria-label="Session Controls"]') as HTMLElement;
    panel.getBoundingClientRect = () => ({
      x: 100, y: 100, left: 100, top: 100, right: 140, bottom: 280,
      width: 40, height: 180, toJSON: () => ({}),
    });

    await act(async () => {
      window.dispatchEvent(new window.PointerEvent("pointermove", { clientX: 100, clientY: 120, pointerType: "touch" }));
      await vi.advanceTimersByTimeAsync(100);
    });
    expect(panel.dataset.peek).toBe("false");

    await act(async () => {
      window.dispatchEvent(new window.PointerEvent("pointermove", { clientX: 100, clientY: 120, pointerType: "mouse" }));
      await vi.advanceTimersByTimeAsync(60);
    });
    expect(panel.dataset.peek).toBe("true");
    await act(async () => {
      window.dispatchEvent(new window.PointerEvent("pointermove", { clientX: 500, clientY: 120, pointerType: "mouse" }));
      await vi.advanceTimersByTimeAsync(100);
    });
    const popover = document.createElement("div");
    popover.setAttribute("data-radix-popper-content-wrapper", "");
    document.body.append(popover);
    await act(async () => {
      popover.dispatchEvent(new window.PointerEvent("pointermove", { bubbles: true, clientX: 500, clientY: 120, pointerType: "mouse" }));
      await vi.advanceTimersByTimeAsync(300);
    });
    expect(panel.dataset.peek).toBe("true");

    await act(async () => {
      const button = container.querySelector("button")!;
      button.dispatchEvent(new window.FocusEvent("focus", { bubbles: true }));
    });
    expect(panel.dataset.peek).toBe("true");
    expect(addListener).toHaveBeenCalledWith("pointermove", expect.any(Function));
    await act(async () => root.unmount());
    unmounted = true;
    expect(removeListener).toHaveBeenCalledWith("pointermove", expect.any(Function));
  });
});
