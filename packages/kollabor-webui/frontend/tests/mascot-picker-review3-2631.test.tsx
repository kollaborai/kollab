// @vitest-environment jsdom
// Clean-room review round 3, on e4f56c4a4.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { type AgentPoolEntry, type EngineApi, type GemAppearance } from "@/api";
import { Avatar, AvatarImageProvider } from "@/components/agents/Avatar";
import { AgentAppearance } from "@/components/gems/GemStudio";
import { GemAppearancePreview, GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { MascotRenderInput } from "@/components/mascots/types";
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

const wearing = (hat: string, extra: GemAppearance["gems"] = {}): GemAppearance => ({
  gems: { ...extra, lapis: { avatar: { kind: "mascot", id: CHARACTER }, partsByCharacter: { [CHARACTER]: { headwear: hat } } } },
});

async function openHat() {
  const tab = [...document.querySelectorAll('[role="tab"]')].find((node) => node.textContent === "Hat");
  await act(async () => {
    tab!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
  });
}

it("a saved hat that is not installed is named, and None is not shown as picked", async () => {
  api.getGemAppearance = vi.fn().mockResolvedValue(wearing("local.gone-hat"));
  await mount(<AgentAppearance agents={[agent()]} focus={{ gem: "lapis" }} onDone={() => {}} />);
  await openHat();
  const none = [...document.querySelectorAll("button[aria-pressed]")].find((node) => node.textContent === "None");
  expect(none?.getAttribute("aria-pressed")).toBe("false");
  expect(document.body.textContent).toContain("Gone Hat isn't installed on this computer");
});

it("an activity change or another agent's look keeps the drawn character's parts", async () => {
  const draw = (draft: GemAppearance, state: string) => (
    <GemAppearancePreview appearance={draft}>
      <Avatar gem="lapis" size={120} animationPriority="active" state={state} />
    </GemAppearancePreview>
  );
  await mount(draw(wearing(HAT), "idle"));
  const first = host.inputs[0] as MascotRenderInput;
  expect(first.appearance.parts?.headwear?.id).toBe(HAT);

  // Re-render in place, as a state change does: the same canvas, its host updated.
  const rerender = (node: React.ReactNode) =>
    act(async () =>
      root.render(
        <TooltipProvider>
          <AvatarImageProvider api={api}>
            <GemAppearanceProvider api={api}>{node}</GemAppearanceProvider>
          </AvatarImageProvider>
        </TooltipProvider>,
      ),
    );
  await rerender(draw(wearing(HAT), "working"));
  await rerender(draw(wearing(HAT, { peridot: { color: "blue" } as never }), "working"));
  expect(host.loaders).toHaveLength(1);
  const inputs = host.inputs as MascotRenderInput[];
  expect(inputs.at(-1)!.activity).not.toBe(first.activity);
  // The host reloads the model when it is handed a new parts object.
  for (const input of inputs) expect(input.appearance.parts).toBe(first.appearance.parts);
});
