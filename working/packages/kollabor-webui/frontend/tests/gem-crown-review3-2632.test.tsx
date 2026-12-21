// @vitest-environment jsdom
// Clean-room review round 3, on a2aba878a.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import hamburger from "../../../../bundles/mascots/examples/hamburger-hat/local.hamburger-hat.json";
import type { AgentPoolEntry, EngineApi, GemAppearance } from "@/api";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { AgentAppearance } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import type { GemProps } from "@/components/gems/gem-engine";
import { headshotKey, headshotSignature } from "@/components/gems/gem-headshot";
import type { GemCrownPart } from "@/components/gems/gem-parts";
import { TooltipProvider } from "@/components/ui/tooltip";
import catalog from "./fixtures/mascot-catalog-response-2631.json";

vi.mock("@/components/mascots/host", () => ({
  mountMascotHost: () => ({ update: () => {}, dispose: () => {} }),
}));
vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => <span data-gem-avatar="" /> }));

describe("the saved portrait of a gem in an installed hat", () => {
  it("has a key the engine takes however many shapes the hat has", () => {
    const hat = structuredClone(hamburger) as GemCrownPart & { visual: { poses: Record<string, unknown[]> } };
    const point = [0.123456, -0.123456];
    hat.visual.poses.default = Array.from({ length: 64 }, () => ({ shape: "polygon", points: Array.from({ length: 32 }, () => point), fill: "#ffffff" }));
    const props = { gem: "lapis", size: 32, hatPart: hat } as GemProps;
    expect(new TextEncoder().encode(headshotKey("lapis", props)).length).toBeLessThanOrEqual(4096);
    const reshaped = structuredClone(hat);
    reshaped.visual.poses.default[0] = { shape: "polygon", points: [[0, 0], [1, 0], [0, 1]], fill: "#ffffff" };
    expect(headshotSignature({ ...props, hatPart: reshaped } as GemProps)).not.toBe(headshotSignature(props));
  });
});

let look: GemAppearance;

describe("a saved installed hat that is gone", () => {
  let element: HTMLDivElement;
  let root: Root;
  let api: EngineApi & { saveGemAppearance: ReturnType<typeof vi.fn> };
  beforeEach(() => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
    }));
    vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
    URL.createObjectURL = () => "blob:poster";
    URL.revokeObjectURL = () => {};
    Element.prototype.scrollIntoView = () => {};
    element = document.createElement("div");
    document.body.append(element);
    root = createRoot(element);
        api = {
      getGemAppearance: vi.fn(async () => look),
      saveGemAppearance: vi.fn(async (next: GemAppearance) => next),
      getMascotCatalog: vi.fn().mockResolvedValue(structuredClone(catalog)),
      getMascotAsset: vi.fn().mockResolvedValue(new Blob([new Uint8Array([1])])),
    } as unknown as EngineApi & { saveGemAppearance: ReturnType<typeof vi.fn> };
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    element.remove();
    document.body.innerHTML = "";
    vi.unstubAllGlobals();
  });

  const open = async () => {
    const agent: AgentPoolEntry = { name: "lapis" };
    const tree = (inner: React.ReactNode) => (
      <TooltipProvider>
        <AvatarImageProvider api={api}>
          <GemAppearanceProvider api={api}>{inner}</GemAppearanceProvider>
        </AvatarImageProvider>
      </TooltipProvider>
    );
    await act(async () => root.render(tree(null)));
    await act(async () => {});
    await act(async () => root.render(tree(<AgentAppearance agents={[agent]} focus={{ gem: "lapis", tab: "hat" }} onDone={() => {}} />)));
    await act(async () => {});
  };
  const chip = (label: string) => [...document.querySelectorAll("button")].find((node) => node.textContent?.trim() === label);
  const notice = () => [...document.querySelectorAll('[role="status"]')].map((node) => node.textContent?.replace(/\s+/g, " ").trim());

  it("says the hat is not installed, and the hat the gem wears instead is picked", async () => {
    look = { revision: "r1", gems: { lapis: { partsByCharacter: { "kollab.gem": { headwear: "local.removed-hat" } } } } } as GemAppearance;
    await open();
    expect(notice()).toContain("Removed Hat isn't installed on this computer, so Lapis wears the hat picked below. Pick another one.");
    expect(chip("Born")?.getAttribute("aria-pressed")).toBe("true");
  });

  it("says an installed hat no longer fits a gem", async () => {
    look = { revision: "r1", gems: { lapis: { hat: "beret", partsByCharacter: { "kollab.gem": { headwear: "local.clay-walker-headwear" } } } } } as GemAppearance;
    await open();
    expect(notice()).toContain("Flat Cap no longer fits Lapis, so Lapis wears the hat picked below. Pick another one.");
    expect(chip("Beret")?.getAttribute("aria-pressed")).toBe("true");
  });

  it("says nothing while the installed hat is there", async () => {
    look = { revision: "r1", gems: { lapis: { partsByCharacter: { "kollab.gem": { headwear: "local.hamburger-hat" } } } } } as GemAppearance;
    await open();
    expect(notice()).toEqual([]);
    expect(chip("Hamburger Hat")?.getAttribute("aria-pressed")).toBe("true");
  });
});
