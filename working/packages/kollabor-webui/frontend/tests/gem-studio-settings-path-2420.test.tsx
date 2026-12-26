// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { GemStudio } from "@/components/gems/GemStudio";
import { AGENT_SETTINGS_TABS } from "@/components/panels/AgentSettings";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.setConfig({ testTimeout: 60_000, hookTimeout: 60_000 }); // they only end a hang
vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => <span /> }));

it("names the way to the look of an agent that lives elsewhere (#2420)", async () => {
  vi.stubGlobal("matchMedia", (media: string) => ({ matches: false, media, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  const api = {
    getGemAppearance: vi.fn().mockResolvedValue({ gems: {} }),
    getMascotCatalog: vi.fn().mockResolvedValue({ items: [], problems: [] }),
  } as unknown as EngineApi;
  try {
    await act(async () => root.render(
      <TooltipProvider><AvatarImageProvider api={api}><GemAppearanceProvider api={api}>
        <GemStudio open onOpenChange={() => {}} agents={[{ name: "lapis" }]} />
      </GemAppearanceProvider></AvatarImageProvider></TooltipProvider>,
    ));
    const look = AGENT_SETTINGS_TABS.find((tab) => tab.id === "appearance")!.label;
    expect(document.querySelector('[role="dialog"]')!.textContent).toContain(`open its menu in the sidebar, then Agent Settings > ${look}.`);
  } finally {
    await act(async () => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  }
});
