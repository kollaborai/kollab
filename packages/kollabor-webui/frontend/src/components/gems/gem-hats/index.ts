import type { FaceFrame, HatStyle } from "../gem-face";
import type { HatDefinition, HatFit, HatSizing } from "./types";
import { partyHat } from "./party";
import { topHat } from "./top";
import { beanieHat } from "./beanie";
import { crownHat } from "./crown";
import { wizardHat } from "./wizard";
import { capHat } from "./cap";
import { headphonesHat } from "./headphones";
import { hardhatHat } from "./hardhat";
import { beretHat } from "./beret";
import { sailorHat } from "./sailor";
import { chefHat } from "./chef";
import { cowboyHat } from "./cowboy";
import { bucketHat } from "./bucket";
import { boaterHat } from "./boater";
import { graduateHat } from "./graduate";
import { aviatorHat } from "./aviator";
import { flowerHat } from "./flower";
import { haloHat } from "./halo";
import { propellerHat } from "./propeller";
import { witchHat } from "./witch";
import { hornsHat } from "./horns";
import { pumpkinHat } from "./pumpkin";
import { santaHat } from "./santa";
import { antlersHat } from "./antlers";
import { elfHat } from "./elf";

export type { HatFit } from "./types";

/** Catalog and renderer stay joined by each variant's own metadata and paint function. */
export const GEM_HATS = {
  party: partyHat,
  top: topHat,
  beanie: beanieHat,
  crown: crownHat,
  wizard: wizardHat,
  cap: capHat,
  headphones: headphonesHat,
  hardhat: hardhatHat,
  beret: beretHat,
  sailor: sailorHat,
  chef: chefHat,
  cowboy: cowboyHat,
  bucket: bucketHat,
  boater: boaterHat,
  graduate: graduateHat,
  aviator: aviatorHat,
  flower: flowerHat,
  halo: haloHat,
  propeller: propellerHat,
  witch: witchHat,
  horns: hornsHat,
  pumpkin: pumpkinHat,
  santa: santaHat,
  antlers: antlersHat,
  elf: elfHat,
} satisfies Record<Exclude<HatStyle, "none">, HatDefinition>;

export const HAT_SIZES: Record<Exclude<HatStyle, "none">, HatSizing> = Object.fromEntries(
  Object.entries(GEM_HATS).map(([id, definition]) => [id, definition.fit]),
) as Record<Exclude<HatStyle, "none">, HatSizing>;

export function drawBuiltInHat(frame: FaceFrame, projection: HatFit) {
  if (frame.hat === "none") return;
  GEM_HATS[frame.hat].paint(frame, projection);
}
