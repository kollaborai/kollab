import type { CoatDefinition } from "./types.ts";
import { hairShort } from "./hair-short.ts";
import { hairLong } from "./hair-long.ts";
import { hairSpiky } from "./hair-spiky.ts";
import { hairMohawk } from "./hair-mohawk.ts";
import { hairBuzz } from "./hair-buzz.ts";
import { hairCrop } from "./hair-crop.ts";
import { hairFringe } from "./hair-fringe.ts";
import { hairBob } from "./hair-bob.ts";
import { hairPage } from "./hair-page.ts";
import { hairMane } from "./hair-mane.ts";
import { hairPlume } from "./hair-plume.ts";
import { hairCrest } from "./hair-crest.ts";
import { hairQuiff } from "./hair-quiff.ts";
import { hairHalo } from "./hair-halo.ts";
import { furShort } from "./fur-short.ts";
import { furShaggy } from "./fur-shaggy.ts";
import { furVelvet } from "./fur-velvet.ts";
import { furPlush } from "./fur-plush.ts";
import { furLong } from "./fur-long.ts";
import { furFlowing } from "./fur-flowing.ts";

/** Shipped coat catalog: each recipe stays joined to its fit and shared painter. */
export const GEM_COATS = {
  "hair.short": hairShort,
  "hair.long": hairLong,
  "hair.spiky": hairSpiky,
  "hair.mohawk": hairMohawk,
  "hair.buzz": hairBuzz,
  "hair.crop": hairCrop,
  "hair.fringe": hairFringe,
  "hair.bob": hairBob,
  "hair.page": hairPage,
  "hair.mane": hairMane,
  "hair.plume": hairPlume,
  "hair.crest": hairCrest,
  "hair.quiff": hairQuiff,
  "hair.halo": hairHalo,
  "fur.short": furShort,
  "fur.shaggy": furShaggy,
  "fur.velvet": furVelvet,
  "fur.plush": furPlush,
  "fur.long": furLong,
  "fur.flowing": furFlowing,
} satisfies Record<string, CoatDefinition>;

export type { CoatDefinition, CoatGeometry, CoatPainter, CoatStyle } from "./types.ts";
