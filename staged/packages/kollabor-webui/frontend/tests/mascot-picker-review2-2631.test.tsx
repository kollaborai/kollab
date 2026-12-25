// @vitest-environment jsdom
// Clean-room review round 2, on dc7522e09.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { type AgentPoolEntry, type EngineApi, type GemAppearance } from "@/api";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { AgentAppearance, GemStudio } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { TooltipProvider } from "@/components/ui/tooltip";
import catalog from "./fixtures/mascot-catalog-response-2631.json";

// The renderer and the gem are WebGL; here they only record what they are handed.
const host = vi.hoisted(() => ({ loaders: [] as unknown[], inputs: [] as unknown[] }));
vi.mock("@/components/mascots/host", () => ({
  mountMascotHost: (_canvas: HTMLCanvasElement, input: unknown, loadAsset: unknown) => {
    host.inputs.push(input);
    host.loaders.push(loadAsset);
    return { update: (next: unknown) => host.inputs.push(next), dispose: () => {} };
  },
}));
vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => <span data-gem-avatar="" /> }));

const CHARACTER = "local.clay-walker";
const HAT = "local.clay-walker-headwear";
const picked = (id: string): GemAppearance => ({ gems: { lapis: { avatar: { kind: "mascot", id } } } });
const blob = () => new Blob([new Uint8Array([1, 2, 3])]);

let element: HTMLDivElement;
let root: Root;
let api: EngineApi;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host.loaders.length = 0;
  host.inputs.length = 0;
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
    getGemAppearance: vi.fn().mockResolvedValue(picked(CHARACTER)),
    getMascotCatalog: vi.fn().mockResolvedValue(structuredClone(catalog)),
    getMascotAsset: vi.fn().mockResolvedValue(blob()),
  } as unknown as EngineApi;
});
afterEach(async () => {
  await act(async () => root.unmount());
  element.remove();
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

// The look loads before the editor mounts, as it does in the app.
async function mount(children: React.ReactNode) {
  const tree = (inner: React.ReactNode) => (
    <TooltipProvider>
      <AvatarImageProvider api={api}>
        <GemAppearanceProvider api={api}>{inner}</GemAppearanceProvider>
      </AvatarImageProvider>
    </TooltipProvider>
  );
  await act(async () => root.render(tree(null)));
  await act(async () => {});
  await act(async () => root.render(tree(children)));
  await act(async () => {});
}

const agent = (avatar?: AgentPoolEntry["avatar"]): AgentPoolEntry => ({ name: "lapis", ...(avatar ? { avatar } : {}) });

it("Gem Studio opens a gem dressed as a character on a tab it has", async () => {
  await mount(<GemStudio open onOpenChange={() => {}} agents={[agent()]} />);
  const selected = document.querySelector('[role="tab"][aria-selected="true"]');
  expect(selected?.textContent).toBe("Hat");
  expect(document.querySelector('[role="tabpanel"]')).not.toBeNull();
});

it("a part that fits the gem and another character names both", async () => {
  const twin = structuredClone(catalog);
  const walker = twin.items.find((item) => item.id === CHARACTER)!;
  // Another installed character whose headwear slot takes the gem crown profile, as the engine allows.
  twin.items.push({
    ...structuredClone(walker),
    id: "local.twin",
    label: "Twin",
    revision: "c".repeat(64),
    slots: { headwear: { profile: "gem.crown.v1", format: "overlay2d", anchor: "Headwear" } },
  } as never);
  api.getMascotCatalog = vi.fn().mockResolvedValue(twin);
  await mount(<AgentAppearance agents={[agent()]} focus={{ gem: "lapis" }} onDone={() => {}} />);
  const tab = [...document.querySelectorAll('[role="tab"]')].find((node) => node.textContent === "Hat");
  await act(async () => {
    tab!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
  });
  expect(document.body.textContent).toContain("Hamburger Hat fits the Roster look and Twin only.");
});
