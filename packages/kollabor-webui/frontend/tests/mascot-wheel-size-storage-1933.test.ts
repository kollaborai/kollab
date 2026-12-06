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
    return createElement("span", { ref, "data-size": size });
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
