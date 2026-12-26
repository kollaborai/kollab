// @vitest-environment jsdom
// #2709: an arrow key that comes before the page has caught up with the last one still counts.
import { act, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { GemStudio } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => <span /> }));

it.each([
  ["the shared tabs", "tab", "aria-selected"],
  ["the Preview activity row", "radio", "aria-checked"],
])("%s follow every one of several quick keys", async (_row, role, chosen) => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  Element.prototype.scrollIntoView = () => {};
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  const api = {
    getGemAppearance: vi.fn().mockResolvedValue({ gems: {} }),
    getMascotCatalog: vi.fn().mockResolvedValue({ catalogRevision: "", items: [] }),
  } as unknown as EngineApi;
  const items = () => [...document.querySelectorAll<HTMLElement>(`[role="${role}"]`)];
  // All of them in one go: no timer runs between two keys.
  const press = (...keys: string[]) =>
    act(async () => keys.forEach((key) => {
      const [name, shift] = key.split("+").reverse();
      document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", { key: name, shiftKey: !!shift, bubbles: true, cancelable: true }));
    }));
  const expectAt = (index: number) => {
    expect(items().indexOf(document.activeElement as HTMLElement)).toBe(index);
    expect(items().findIndex((item) => item.getAttribute(chosen) === "true")).toBe(index);
  };
  try {
    await act(async () => root.render(
      <TooltipProvider><AvatarImageProvider api={api}><GemAppearanceProvider api={api}>
        <GemStudio open onOpenChange={() => {}} agents={[{ name: "lapis" }]} />
      </GemAppearanceProvider></AvatarImageProvider></TooltipProvider>,
    ));
    await act(async () => items()[0].focus());

    await press("ArrowRight", "ArrowRight", "ArrowRight");
    expectAt(3);
    await press("ArrowLeft", "ArrowLeft");
    expectAt(1);
    await press("End", "ArrowRight", "ArrowLeft"); // past the last one is the first one
    expectAt(items().length - 1);
    await press("Home", "Shift+ArrowRight"); // with a modifier it is another key
    expectAt(0);
  } finally {
    await act(async () => root.unmount());
    element.remove();
    vi.unstubAllGlobals();
  }
});

// Plugins use these tabs too, with Radix's own settings.
it.each([
  ["from right to left", { dir: "rtl" as const }, {}, "ArrowRight", 2],
  ["from right to left, the other way", { dir: "rtl" as const }, {}, "ArrowLeft", 1],
  ["in a column", { orientation: "vertical" as const }, {}, "ArrowRight", 0],
  ["in a column, down", { orientation: "vertical" as const }, {}, "ArrowDown", 1],
  ["with an end", {}, { loop: false }, "ArrowLeft", 0],
  ["around the end", {}, {}, "ArrowLeft", 2],
])("tabs %s keep Radix's keys", async (_name, tabs, list, key, index) => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  try {
    await act(async () => root.render(
      <Tabs defaultValue="0" {...tabs}><TabsList {...list}>{["0", "1", "2"].map((n) => <TabsTrigger key={n} value={n}>{n}</TabsTrigger>)}</TabsList></Tabs>,
    ));
    const items = [...element.querySelectorAll<HTMLElement>('[role="tab"]')];
    await act(async () => items[0].focus());
    vi.useFakeTimers(); // Radix moves the focus in a timer
    await act(async () => {
      items[0].dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
      vi.runAllTimers();
    });
    expect(items.indexOf(document.activeElement as HTMLElement)).toBe(index);
  } finally {
    vi.useRealTimers();
    await act(async () => root.unmount());
    element.remove();
  }
});

it("quick keys go past tabs that take no focus, and the row's own key handler still runs", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  const own = vi.fn();
  try {
    await act(async () => root.render(
      <Tabs defaultValue="first">
        <TabsList onKeyDownCapture={own}>
          <TabsTrigger value="first">First</TabsTrigger>
          <TabsTrigger value="hidden" hidden>Hidden</TabsTrigger>
          <TabsTrigger value="link" asChild><a href="#link">Link</a></TabsTrigger>
          <TabsTrigger value="off" disabled>Off</TabsTrigger>
          <TabsTrigger value="last">Last</TabsTrigger>
        </TabsList>
      </Tabs>,
    ));
    await act(async () => element.querySelector<HTMLElement>('[role="tab"]')!.focus());
    const at: (string | null)[] = [];
    await act(async () => ["ArrowRight", "ArrowRight", "ArrowRight", "ArrowLeft", "ArrowLeft", "ArrowLeft"].forEach((key) => {
      document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
      at.push(document.activeElement!.textContent);
    }));
    expect(at).toEqual(["Link", "Last", "First", "Last", "Link", "First"]);
    expect(own).toHaveBeenCalledTimes(6);
  } finally {
    await act(async () => root.unmount());
    element.remove();
  }
});

it.each([
  ["the tab", { onKeyDown: (event: ReactKeyboardEvent) => event.preventDefault() }, {}],
  ["the row", {}, { onKeyDownCapture: (event: ReactKeyboardEvent) => event.preventDefault() }],
])("an arrow key that %s keeps for itself moves nothing", async (_name, tab, list) => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  vi.useFakeTimers();
  try {
    await act(async () => root.render(
      <Tabs defaultValue="0"><TabsList {...list}><TabsTrigger value="0" {...tab}>0</TabsTrigger><TabsTrigger value="1">1</TabsTrigger></TabsList></Tabs>,
    ));
    const [first] = element.querySelectorAll<HTMLElement>('[role="tab"]');
    await act(async () => {
      first.focus();
      first.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true, cancelable: true }));
      vi.runAllTimers();
    });
    expect(document.activeElement).toBe(first);
    expect(first.getAttribute("aria-selected")).toBe("true");
  } finally {
    vi.useRealTimers();
    await act(async () => root.unmount());
    element.remove();
  }
});
