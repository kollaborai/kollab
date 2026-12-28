// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { AgentPoolEntry, EngineApi } from "@/api";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { AgentAppearance } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { HAT_STYLES, SEASONS } from "@/components/gems/gem-face";
import { TooltipProvider } from "@/components/ui/tooltip";
import catalog from "./fixtures/mascot-catalog-response-2631.json";

vi.mock("@/components/mascots/host", () => ({ mountMascotHost: () => ({ update() {}, dispose() {} }) }));
vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => <span /> }));

it("shows all hat groups in the season chip order", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = {
    getGemAppearance: vi.fn().mockResolvedValue({ gems: {} }),
    getMascotCatalog: vi.fn().mockResolvedValue(structuredClone(catalog)),
    getMascotAsset: vi.fn().mockResolvedValue(new Blob([new Uint8Array([1])])),
  } as unknown as EngineApi;
  const agent: AgentPoolEntry = { name: "lapis" };
  try {
    await act(async () => root.render(<TooltipProvider><AvatarImageProvider api={api}><GemAppearanceProvider api={api}><AgentAppearance agents={[agent]} focus={{ gem: "lapis", tab: "hat" }} onDone={() => {}} /></GemAppearanceProvider></AvatarImageProvider></TooltipProvider>));
    await act(async () => {});
    const groups = [...new Set(HAT_STYLES.map((hat) => hat.group))];
    const headings = [...element.querySelectorAll("p")].map((p) => p.textContent).filter((text) => groups.includes(text ?? ""));
    expect(headings).toEqual(["Everyday", ...SEASONS.filter((season) => groups.includes(season.label)).map((season) => season.label)]);
    for (const hat of HAT_STYLES) expect([...element.querySelectorAll("button")].some((button) => button.textContent?.trim() === hat.label)).toBe(true);
  } finally {
    await act(async () => root.unmount());
    element.remove();
    vi.unstubAllGlobals();
  }
});
