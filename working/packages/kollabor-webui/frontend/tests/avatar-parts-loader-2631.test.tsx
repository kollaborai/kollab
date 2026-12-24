// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { EngineApi, GemAppearance } from "@/api";
import { Avatar, AvatarImageProvider } from "@/components/agents/Avatar";
import { GemAppearancePreview, GemAppearanceProvider } from "@/components/gems/gem-appearance";
import type { MascotAssetLoader, MascotRenderInput } from "@/components/mascots/types";
import catalog from "./fixtures/mascot-catalog-response-2631.json";

// The renderer is WebGL; here it only records what Avatar hands it.
const host = vi.hoisted(() => ({ loaders: [] as unknown[], inputs: [] as unknown[] }));
vi.mock("@/components/mascots/host", () => ({
  mountMascotHost: (_canvas: HTMLCanvasElement, input: unknown, loadAsset: unknown) => {
    host.inputs.push(input);
    host.loaders.push(loadAsset);
    return { update: (next: unknown) => host.inputs.push(next), dispose: () => {} };
  },
}));

const CHARACTER = "local.clay-walker";
const HAT = "local.clay-walker-headwear";
const look = (parts?: Record<string, string>): GemAppearance => ({
  gems: { lapis: { avatar: { kind: "mascot", id: CHARACTER }, ...(parts ? { partsByCharacter: { [CHARACTER]: parts } } : {}) } },
});

let element: HTMLDivElement;
let root: Root;
let api: EngineApi;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host.loaders.length = 0;
  host.inputs.length = 0;
  element = document.createElement("div");
  document.body.append(element);
  root = createRoot(element);
  api = {
    getGemAppearance: vi.fn().mockResolvedValue(look()),
    getMascotCatalog: vi.fn().mockResolvedValue(structuredClone(catalog)),
    getMascotAsset: vi.fn().mockResolvedValue(new Blob([new Uint8Array([1, 2, 3])])),
  } as unknown as EngineApi;
});
afterEach(async () => {
  await act(async () => root.unmount());
  element.remove();
});

const render = (draft: GemAppearance) =>
  act(async () =>
    root.render(
      <AvatarImageProvider api={api}>
        <GemAppearanceProvider api={api}>
          <GemAppearancePreview appearance={draft}>
            <Avatar gem="lapis" size={120} animationPriority="active" />
          </GemAppearancePreview>
        </GemAppearanceProvider>
      </AvatarImageProvider>,
    ),
  );

it("a hat picked after the character is on screen can load its model", async () => {
  await render(look());
  await act(async () => {});
  expect(host.loaders).toHaveLength(1);

  await render(look({ headwear: HAT }));
  await act(async () => {});
  const latest = host.inputs.at(-1) as MascotRenderInput;
  const hat = latest.appearance.parts?.headwear;
  expect(hat?.id).toBe(HAT);
  // The host keeps the loader it was mounted with, so that loader must serve the hat picked later.
  const loadAsset = host.loaders[0] as MascotAssetLoader;
  await expect(loadAsset(hat!, "model")).resolves.toBeInstanceOf(ArrayBuffer);
});
