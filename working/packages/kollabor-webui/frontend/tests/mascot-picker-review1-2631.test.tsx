// @vitest-environment jsdom
// Clean-room review round 1, on ab374625a.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, type AgentPoolEntry, type EngineApi, type GemAppearance } from "@/api";
import { Avatar, AvatarImageProvider } from "@/components/agents/Avatar";
import { AgentAppearance, GemStudio } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { MascotAssetLoader, MascotRenderInput } from "@/components/mascots/types";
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

it("an asset the engine no longer has refreshes the catalog and draws the new revision", async () => {
  const next = structuredClone(catalog);
  next.catalogRevision = "a".repeat(64);
  next.items.find((item) => item.id === CHARACTER)!.revision = "b".repeat(64);
  api.getMascotCatalog = vi.fn().mockResolvedValueOnce(structuredClone(catalog)).mockResolvedValue(next);
  api.getMascotAsset = vi.fn().mockRejectedValueOnce(new ApiError("Not Found", 404, null)).mockResolvedValue(blob());
  await mount(<Avatar gem="lapis" size={120} animationPriority="active" />);
  expect(host.loaders).toHaveLength(1);

  const first = host.inputs[0] as MascotRenderInput;
  await expect((host.loaders[0] as MascotAssetLoader)(first.appearance.character, "model")).rejects.toBeInstanceOf(ApiError);
  await act(async () => {});
  await act(async () => {});

  const latest = host.inputs.at(-1) as MascotRenderInput;
  expect(latest.appearance.character.revision).toBe("b".repeat(64));
});

it("a saved character that is gone is named even when the roster's own character draws", async () => {
  api.getGemAppearance = vi.fn().mockResolvedValue(picked("local.puddle"));
  await mount(<AgentAppearance agents={[agent({ kind: "mascot", id: CHARACTER })]} focus={{ gem: "lapis" }} onDone={() => {}} />);
  expect(document.body.textContent).toContain("Puddle isn't installed on this computer");
});

it("Gem Studio's gem list shows a saved character", async () => {
  await mount(<GemStudio open onOpenChange={() => {}} agents={[agent()]} />);
  const list = document.querySelector('nav[aria-label="Gems"]');
  expect(list).not.toBeNull();
  expect(list!.querySelector("[data-gem-avatar]")).toBeNull();
  expect(list!.querySelector("canvas")).not.toBeNull();
});

it("a part is said to fit only the characters it is compatible with", async () => {
  const flat = structuredClone(catalog);
  // Same profile as Clay Walker's headwear slot, but a 2D overlay: it fits no installed character.
  flat.items.find((item) => item.id === HAT)!.visual = { format: "overlay2d", poses: { default: [] } } as never;
  api.getMascotCatalog = vi.fn().mockResolvedValue(flat);
  await mount(<AgentAppearance agents={[agent()]} focus={{ gem: "lapis" }} onDone={() => {}} />);
  const tab = [...document.querySelectorAll('[role="tab"]')].find((node) => node.textContent === "Hat");
  expect(tab).toBeDefined();
  await act(async () => {
    tab!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
  });
  const text = document.body.textContent ?? "";
  expect(text).toContain("Flat Cap fits a character that isn't installed only.");
  expect(text).not.toContain("Flat Cap fits Clay Walker only.");
});
