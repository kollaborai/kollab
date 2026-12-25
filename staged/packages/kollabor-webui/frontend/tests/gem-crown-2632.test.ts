import { describe, expect, it } from "vitest";
import hamburger from "../../../../bundles/mascots/examples/hamburger-hat/local.hamburger-hat.json";
import { headshotSignature } from "@/components/gems/gem-headshot";
import { gemHatPick } from "@/components/gems/gem-look";
import { isGemCrownPart, type GemCrownPart } from "@/components/gems/gem-parts";

// #2632: installed gem hats. The Hamburger Hat example is the reference package.
const hat = hamburger as GemCrownPart;
const variant = (patch: (part: Record<string, any>) => void) => {
  const part = structuredClone(hamburger) as Record<string, any>;
  patch(part);
  return part;
};

describe("isGemCrownPart", () => {
  it("accepts the Hamburger Hat example", () => {
    expect(isGemCrownPart(hamburger)).toBe(true);
  });

  it("refuses a part made for another profile, slot or format", () => {
    expect(isGemCrownPart(variant((p) => { p.profile = "humanoid.head.v1"; }))).toBe(false);
    expect(isGemCrownPart(variant((p) => { p.slot = "face"; }))).toBe(false);
    expect(isGemCrownPart(variant((p) => { p.visual.format = "gltf"; }))).toBe(false);
  });

  it("refuses geometry the canvas should never see", () => {
    expect(isGemCrownPart(variant((p) => { p.visual.poses.default[0].fill = "url(#x)"; }))).toBe(false);
    expect(isGemCrownPart(variant((p) => { p.visual.poses.default[0].cx = Number.NaN; }))).toBe(false);
    expect(isGemCrownPart(variant((p) => { p.visual.poses.default = [{ shape: "polygon", fill: "#ffffff", points: Array(33).fill([0, 0]) }]; }))).toBe(false);
    expect(isGemCrownPart(variant((p) => { p.visual.poses = { sleeping: p.visual.poses.default }; }))).toBe(false);
    expect(isGemCrownPart(variant((p) => { p.visual.fit.coat = "melt"; }))).toBe(false);
  });
});

describe("gemHatPick", () => {
  it("saves an installed hat as the gem's headwear and drops the built-in pick", () => {
    expect(gemHatPick({ hat: "top" }, {}, "local.hamburger-hat")).toEqual({
      hat: undefined,
      partsByCharacter: { "kollab.gem": { headwear: "local.hamburger-hat" } },
    });
  });

  it("clears the installed hat when a built-in hat, Born or Auto is picked, and keeps other characters' parts", () => {
    const look = { partsByCharacter: { "kollab.gem": { headwear: "local.hamburger-hat" }, "local.clay-walker": { headwear: "local.flat-cap" } } };
    expect(gemHatPick(look, { hat: "crown" }, null)).toEqual({ hat: "crown", partsByCharacter: { "local.clay-walker": { headwear: "local.flat-cap" } } });
    expect(gemHatPick({ partsByCharacter: { "kollab.gem": { headwear: "local.hamburger-hat" } } }, { hat: undefined }, null))
      .toEqual({ hat: undefined, partsByCharacter: undefined });
  });
});

describe("headshotSignature", () => {
  it("is a new portrait when an installed hat is put on or reinstalled with new shapes", () => {
    const bare = headshotSignature({ gem: "lapis" });
    const capped = headshotSignature({ gem: "lapis", hatPart: hat });
    expect(capped).not.toBe(bare);
    const recolored = variant((part) => { part.visual.poses.default[0].fill = "#123456"; }) as GemCrownPart;
    expect(headshotSignature({ gem: "lapis", hatPart: recolored })).not.toBe(capped);
  });
});
