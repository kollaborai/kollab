// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { GemStudio } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { EngineApi } from "@/api";

vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => null }));
vi.mock("@/components/mascots/host", () => ({ mountMascotHost: () => ({ update() {}, dispose() {} }) }));

it("tells people how to find another agent's appearance settings", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  const api = { getGemAppearance: vi.fn().mockResolvedValue({ gems: {} }), getMascotCatalog: vi.fn().mockResolvedValue({ items: [] }) } as unknown as EngineApi;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  try {
    await act(async () => root.render(<TooltipProvider><AvatarImageProvider api={api}><GemAppearanceProvider api={api}><GemStudio open onOpenChange={() => {}} agents={[]} /></GemAppearanceProvider></AvatarImageProvider></TooltipProvider>));
    const intro = document.querySelector('[aria-label="Gem Studio introduction"]');
    expect(intro?.textContent).toContain("Actions for the agent → Agent Settings → Appearance");
    expect(intro?.textContent).toContain("Settings → App Settings → Network → Devices");
    expect(intro?.textContent).toContain("Device and Agent → Open Agent Settings → Appearance");
  } finally {
    await act(async () => root.unmount());
    element.remove();
    vi.unstubAllGlobals();
  }
});
