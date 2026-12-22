// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { EngineApi, GemAppearance } from "@/api";
import { Avatar, AvatarImageProvider } from "@/components/agents/Avatar";
import { GemAppearancePreview, GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { GEM_PAD } from "@/components/gems/gem-engine";
import type { MascotRenderInput } from "@/components/mascots/types";
import catalog from "./fixtures/mascot-catalog-response-2631.json";

// #2631 review: a character in a sidebar row drew at 60% of a gem's height beside it. Gems draw on a canvas
// GEM_PAD times their box (overhanging it for props); a character's canvas does the same, so the two match.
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
const look = (): GemAppearance => ({ gems: { lapis: { avatar: { kind: "mascot", id: CHARACTER } } } });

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
            <Avatar gem="lapis" size={36} />
          </GemAppearancePreview>
        </GemAppearanceProvider>
      </AvatarImageProvider>,
    ),
  );

it("draws a character on a canvas that overhangs its box like a gem's", async () => {
  await render(look());
  await act(async () => {});
  const canvas = element.querySelector("canvas")!;
  const box = canvas.parentElement!;
  const rem = (value: string) => Number.parseFloat(value);
  expect(rem(canvas.style.width)).toBeCloseTo(rem(box.style.width) * GEM_PAD, 5);
  expect(rem(canvas.style.left)).toBeCloseTo((-(GEM_PAD - 1) / 2) * rem(box.style.width), 5);
  const input = host.inputs.at(-1) as MascotRenderInput;
  expect(input.viewport.width).toBeCloseTo(36 * GEM_PAD, 5);
});
