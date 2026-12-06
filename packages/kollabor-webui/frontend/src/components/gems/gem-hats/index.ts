import type { FaceFrame, HatStyle } from "../gem-face.ts";
import type { HatDefinition, HatFit, HatSizing } from "./types.ts";
import { partyHat } from "./party.ts";
import { topHat } from "./top.ts";
import { beanieHat } from "./beanie.ts";
import { crownHat } from "./crown.ts";
import { wizardHat } from "./wizard.ts";
import { capHat } from "./cap.ts";
import { headphonesHat } from "./headphones.ts";
import { hardhatHat } from "./hardhat.ts";
import { beretHat } from "./beret.ts";
import { sailorHat } from "./sailor.ts";
import { chefHat } from "./chef.ts";
import { cowboyHat } from "./cowboy.ts";
import { bucketHat } from "./bucket.ts";
import { boaterHat } from "./boater.ts";
import { graduateHat } from "./graduate.ts";
import { aviatorHat } from "./aviator.ts";
import { flowerHat } from "./flower.ts";
import { haloHat } from "./halo.ts";
import { propellerHat } from "./propeller.ts";
import { witchHat } from "./witch.ts";
import { hornsHat } from "./horns.ts";
import { pumpkinHat } from "./pumpkin.ts";
import { santaHat } from "./santa.ts";
import { antlersHat } from "./antlers.ts";
import { elfHat } from "./elf.ts";

export type { HatFit } from "./types.ts";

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
