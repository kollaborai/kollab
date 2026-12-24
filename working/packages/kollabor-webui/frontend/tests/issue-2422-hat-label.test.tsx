// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { GemStudio } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => <span /> }));

it("labels the default hat choices and explains Auto in plain language", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  Element.prototype.scrollIntoView = () => {};
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = {
    getGemAppearance: vi.fn().mockResolvedValue({ gems: {} }),
    getMascotCatalog: vi.fn().mockResolvedValue({ catalogRevision: "", items: [] }),
  } as unknown as EngineApi;
  const tree = (children: React.ReactNode) => <TooltipProvider><AvatarImageProvider api={api}><GemAppearanceProvider api={api}>{children}</GemAppearanceProvider></AvatarImageProvider></TooltipProvider>;
  try {
    await act(async () => root.render(tree(null)));
    await act(async () => {});
    await act(async () => root.render(tree(<GemStudio open focus={{ gem: "lapis", tab: "hat" }} onOpenChange={() => {}} agents={[{ name: "lapis" }]} />)));
    const tab = [...document.querySelectorAll('[role="tab"]')].find((node) => node.textContent === "Hat");
    expect(tab).toBeDefined();
    await act(async () => { tab!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 })); });
    const panel = document.querySelector('[role="tabpanel"][data-state="active"]')!;
    const born = [...panel.querySelectorAll("button")].find((node) => node.textContent?.trim() === "Born")!;
    const auto = [...panel.querySelectorAll("button")].find((node) => node.textContent?.trim() === "Auto")!;
    expect(born).toBeDefined();
    expect(auto).toBeDefined();
    const group = born.parentElement?.parentElement;
    expect(group?.textContent).toContain("Hat selection");
    expect(group?.contains(auto)).toBe(true);
    expect(panel.textContent).toContain("Auto picks a hat for its kind");
    expect(panel.textContent).not.toContain("caste");
  } finally {
    await act(async () => root.unmount());
    element.remove();
    vi.unstubAllGlobals();
  }
});
