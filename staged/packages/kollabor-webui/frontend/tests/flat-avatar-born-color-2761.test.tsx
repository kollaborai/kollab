// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it } from "vitest";

import type { AvatarSpec, GemAppearance } from "@/api";
import { Avatar } from "@/components/agents/Avatar";
import { tileColor } from "@/components/agents/avatar-model";
import { GEM_LOOK_VOCABULARY, GemAppearancePreview } from "@/components/gems/gem-appearance";
import { resolveGemLook } from "@/components/gems/gem-look";

let element: HTMLDivElement;
let root: Root;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div");
  document.body.append(element);
  root = createRoot(element);
});
afterEach(async () => {
  await act(async () => root.unmount());
  element.remove();
});

const background = async (avatar: AvatarSpec, name: string, appearance: GemAppearance = {}, color?: number[]) => {
  await act(async () => root.render(
    <GemAppearancePreview appearance={appearance}>
      <Avatar gem={name} avatar={avatar} color={color} />
    </GemAppearancePreview>,
  ));
  return (element.firstElementChild?.firstElementChild as HTMLElement).style.background;
};
const css = (color: readonly number[]) => `rgb(${color.join(", ")})`;

it.each<AvatarSpec>([
  { kind: "initials" },
  { kind: "emoji", value: "🌟" },
  { kind: "image", url: "data:image/png;base64,AA==" },
])("uses the agent's born color for a $kind tile", async (avatar) => {
  const name = "independent-agent";
  const born = resolveGemLook({}, name, GEM_LOOK_VOCABULARY).bornColor!;
  expect(born).not.toEqual(tileColor(undefined, name));
  expect(await background(avatar, name)).toBe(css(born));
});

it("prefers saved color, then roster color, and keeps the pool fallback", async () => {
  const avatar: AvatarSpec = { kind: "initials" };
  const roster = [12, 34, 56];
  const saved = [78, 90, 123];
  expect(await background(avatar, "independent-agent", { gems: { "independent-agent": { color: saved } } }, roster)).toBe(css(saved));
  expect(await background(avatar, "independent-agent", {}, roster)).toBe(css(roster));
  expect(await background(avatar, "lapis")).toBe(css(tileColor(undefined, "lapis")));
});
