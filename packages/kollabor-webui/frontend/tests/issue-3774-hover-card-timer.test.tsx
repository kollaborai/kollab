// @vitest-environment jsdom
import { act, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { ClampText } from "@/components/shell/ClampText";
import { MENU_CARDS, MenuHoverCard } from "@/components/shell/MenuHoverCard";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it.each<[string, ReactElement]>([
  ["menu row", <MenuHoverCard card={MENU_CARDS.help}><button>Row</button></MenuHoverCard>],
  ["clamped text", <ClampText text="Row" title="Message" />],
])("ignores leftover open timers after unmounting %s", (_name, component) => {
  window.matchMedia = (() => ({
    matches: false, media: "", onchange: null, addEventListener: () => {}, removeEventListener: () => {},
    addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  vi.useFakeTimers();
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  act(() => root.render(component));
  const row = host.firstElementChild!;
  act(() => {
    row.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    row.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    root.unmount();
  });
  host.remove();
  vi.stubGlobal("window", undefined);
  expect(() => vi.advanceTimersByTime(1000)).not.toThrow();
});
