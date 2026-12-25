// @vitest-environment jsdom
// #2709: an arrow key that comes before the page has caught up with the last one still counts.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { GemStudio } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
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
