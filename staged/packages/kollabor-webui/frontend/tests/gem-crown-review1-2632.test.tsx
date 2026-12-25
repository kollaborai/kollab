// @vitest-environment jsdom
// Clean-room review round 1, on 4d893dbf4.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import hamburger from "../../../../bundles/mascots/examples/hamburger-hat/local.hamburger-hat.json";
import type { AgentPoolEntry, EngineApi, GemAppearance } from "@/api";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { AgentAppearance } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { drawGemCrownPart, isGemCrownPart, type GemCrownPart } from "@/components/gems/gem-parts";
import { TooltipProvider } from "@/components/ui/tooltip";
import catalog from "./fixtures/mascot-catalog-response-2631.json";

vi.mock("@/components/mascots/host", () => ({
  mountMascotHost: () => ({ update: () => {}, dispose: () => {} }),
}));
vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => <span data-gem-avatar="" /> }));

const HAT = "local.hamburger-hat";
const variant = (patch: (part: Record<string, any>) => void) => {
  const part = structuredClone(hamburger) as Record<string, any>;
  patch(part);
  return part;
};
const square = (fill: string) => [{ shape: "roundedRect", x: -0.5, y: -0.5, width: 1, height: 0.5, radius: 0, fill }];

describe("installed hats the engine accepts", () => {
  it("are drawable however small their positive sizes are", () => {
    expect(isGemCrownPart(variant((p) => { p.visual.fit.band = 0.00001; p.visual.fit.fit = 0.00001; p.visual.fit.rise = 0.00001; }))).toBe(true);
    expect(isGemCrownPart(variant((p) => {
      p.visual.poses.default = [
        { shape: "ellipse", cx: 0, cy: 0, rx: 0.00001, ry: 0.00001, fill: "#ffffff" },
        { shape: "roundedRect", x: 0, y: 0, width: 0.00001, height: 0.00001, radius: 0, fill: "#ffffff" },
      ];
    }))).toBe(true);
    expect(isGemCrownPart(variant((p) => { p.visual.fit.band = 0; }))).toBe(false);
  });

  it("may have a working pose, which the working activities wear", () => {
    const part = variant((p) => { p.visual.poses = { default: square("#000000"), working: square("#ff0000") }; });
    expect(isGemCrownPart(part)).toBe(true);
    const fills: string[] = [];
    const ctx = new Proxy({} as Record<string, unknown>, {
      get: (_target, key) => (key === "fillStyle" ? fills.at(-1) : () => ({ addColorStop() {} })),
      set: (_target, key, value) => {
        if (key === "fillStyle") fills.push(String(value));
        return true;
      },
    }) as unknown as CanvasRenderingContext2D;
    const fit = { x: 0, y: 0, angle: 0, squash: 1, k: 10 } as Parameters<typeof drawGemCrownPart>[3];
    drawGemCrownPart(ctx, part as GemCrownPart, "typing", fit);
    expect(fills.at(-1)).toBe("#ff0000");
    drawGemCrownPart(ctx, part as GemCrownPart, "idle", fit);
    expect(fills.at(-1)).toBe("#000000");
  });
});

describe("Random Look", () => {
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
    const look: GemAppearance = { revision: "r1", gems: { lapis: { partsByCharacter: { "kollab.gem": { headwear: HAT } } } } } as GemAppearance;
    api = {
      getGemAppearance: vi.fn().mockResolvedValue(look),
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

  it("puts on the built-in hat it picks in place of an installed hat", async () => {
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
    await act(async () => root.render(tree(<AgentAppearance agents={[agent]} focus={{ gem: "lapis" }} onDone={() => {}} />)));
    await act(async () => {});
    const button = (label: string) => [...document.querySelectorAll("button")].find((node) => node.textContent?.trim() === label);
    await act(async () => button("Random Look")!.click());
    await act(async () => button("Save")!.click());
    await act(async () => {});
    expect(api.saveGemAppearance).toHaveBeenCalledTimes(1);
    const saved = api.saveGemAppearance.mock.calls[0][0] as GemAppearance;
    const lapis = saved.gems?.lapis as Record<string, any>;
    expect(lapis.hat).toEqual(expect.any(String));
    expect(lapis.partsByCharacter?.["kollab.gem"]?.headwear).toBeUndefined();
  });
});
