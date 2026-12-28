// @vitest-environment jsdom
import { act, createElement, type ComponentType } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import * as AvatarComponents from "../src/components/agents/Avatar";

vi.mock("../src/components/gems/GemAvatar", () => ({
  GemAvatar: ({ size = 32 }: { size?: number }) =>
    createElement("canvas", { width: size, height: size, "data-size": size }),
}));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const roots: Root[] = [];
afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  localStorage.clear();
});

test("a wheel over a mounted mascot changes its rendered canvas size", () => {
  const component = ("MascotAvatar" in AvatarComponents ? AvatarComponents.MascotAvatar : AvatarComponents.Avatar) as ComponentType<{
    gem: string;
    size: number;
    spot: string;
  }>;
  const container = document.createElement("div");
  const root = createRoot(container);
  roots.push(root);
  act(() => root.render(createElement(component, { gem: "wheel-test", size: 40, spot: "wheel-test" })));
  const canvas = container.querySelector("canvas")!;
  const before = canvas.width;
  const wheel = new WheelEvent("wheel", { deltaY: -100, bubbles: true, cancelable: true });
  act(() => canvas.dispatchEvent(wheel));
  expect(wheel.defaultPrevented).toBe(true);
  expect(canvas.width).toBeGreaterThan(before);
});
