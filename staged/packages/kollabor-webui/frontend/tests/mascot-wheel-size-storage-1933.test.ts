// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { useWheelSize } from "../src/components/agents/use-wheel-size";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let roots: Root[] = [];
const localStorageDescriptor = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
afterEach(() => {
  act(() => roots.forEach((root) => root.unmount()));
  roots = [];
  vi.unstubAllGlobals();
  if (localStorageDescriptor) Object.defineProperty(globalThis, "localStorage", localStorageDescriptor);
  else Reflect.deleteProperty(globalThis, "localStorage");
});

function mount() {
  function Probe() {
    const [size, ref] = useWheelSize<HTMLSpanElement>("probe", 40);
    return createElement("button", null, createElement("span", { ref, "data-size": size }, createElement("span", { "data-mascot-visual": true })));
  }
  const container = document.createElement("div");
  const root = createRoot(container);
  roots.push(root);
  act(() => root.render(createElement(Probe)));
  return container;
}

test("mascot renders when the browser denies localStorage access", () => {
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    get: () => { throw new DOMException("denied", "SecurityError"); },
  });
  expect(() => mount()).not.toThrow();
});

test("mascot still resizes when localStorage writes are denied", () => {
  vi.stubGlobal("localStorage", {
    getItem: () => null,
    setItem: () => { throw new DOMException("denied", "SecurityError"); },
  });
  const container = mount();
  const target = container.querySelector("span")!;
  act(() => target.dispatchEvent(new WheelEvent("wheel", { deltaY: -100, bubbles: true, cancelable: true })));
  expect(Number(target.dataset.size)).toBeGreaterThan(40);
});

function touchEvent(type: string, points: Array<{ identifier: number; clientX: number; clientY: number }>, cancelable = true) {
  const event = new Event(type, { bubbles: true, cancelable });
  Object.defineProperty(event, "touches", { value: points });
  return event;
}

test("vertical swipes resize the mascot and release scrolling at the bounds", () => {
  vi.stubGlobal("localStorage", { getItem: () => null, setItem: vi.fn() });
  const target = mount().querySelector("span")!;
  const finger = (y: number) => [{ identifier: 1, clientX: 20, clientY: y }];
  act(() => target.dispatchEvent(touchEvent("touchstart", finger(200))));
  const up = touchEvent("touchmove", finger(100));
  act(() => target.dispatchEvent(up));
  expect(up.defaultPrevented).toBe(true);
  expect(Number(target.dataset.size)).toBeGreaterThan(40);
  const down = touchEvent("touchmove", finger(200));
  act(() => target.dispatchEvent(down));
  expect(Number(target.dataset.size)).toBe(40);
  const atLimit = touchEvent("touchmove", finger(250));
  act(() => target.dispatchEvent(atLimit));
  expect(atLimit.defaultPrevented).toBe(false);
});

test("a swipe beginning on the mascot visual resizes its enclosing button", () => {
  vi.stubGlobal("localStorage", { getItem: () => null, setItem: vi.fn() });
  const target = mount();
  const visual = target.querySelector("[data-mascot-visual]")!;
  const finger = (y: number) => [{ identifier: 1, clientX: 20, clientY: y }];
  act(() => visual.dispatchEvent(touchEvent("touchstart", finger(100))));
  const move = touchEvent("touchmove", finger(30));
  act(() => visual.dispatchEvent(move));
  expect(move.defaultPrevented).toBe(true);
  expect(Number(target.querySelector("span")!.dataset.size)).toBeGreaterThan(40);
});

test("horizontal and multi-touch gestures do not resize the mascot", () => {
  vi.stubGlobal("localStorage", { getItem: () => null, setItem: vi.fn() });
  const target = mount().querySelector("span")!;
  const point = (x: number, y: number, identifier = 1) => ({ identifier, clientX: x, clientY: y });
  act(() => target.dispatchEvent(touchEvent("touchstart", [point(20, 100)])));
  const horizontal = touchEvent("touchmove", [point(100, 90)]);
  act(() => target.dispatchEvent(horizontal));
  expect(horizontal.defaultPrevented).toBe(false);
  act(() => target.dispatchEvent(touchEvent("touchstart", [point(20, 100)])));
  const pinch = touchEvent("touchmove", [point(20, 10), point(30, 20, 2)]);
  act(() => target.dispatchEvent(pinch));
  expect(pinch.defaultPrevented).toBe(false);
  expect(Number(target.dataset.size)).toBe(40);
});
