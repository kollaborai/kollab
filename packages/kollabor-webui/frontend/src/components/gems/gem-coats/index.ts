import type { CoatDefinition } from "./types";
import { hairShort } from "./hair-short";
import { hairLong } from "./hair-long";
import { hairSpiky } from "./hair-spiky";
import { hairMohawk } from "./hair-mohawk";
import { hairBuzz } from "./hair-buzz";
import { hairCrop } from "./hair-crop";
import { hairFringe } from "./hair-fringe";
import { hairBob } from "./hair-bob";
import { hairPage } from "./hair-page";
import { hairMane } from "./hair-mane";
import { hairPlume } from "./hair-plume";
import { hairCrest } from "./hair-crest";
import { hairQuiff } from "./hair-quiff";
import { hairHalo } from "./hair-halo";
import { furShort } from "./fur-short";
import { furShaggy } from "./fur-shaggy";
import { furVelvet } from "./fur-velvet";
import { furPlush } from "./fur-plush";
import { furLong } from "./fur-long";
import { furFlowing } from "./fur-flowing";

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

export type { CoatDefinition, CoatGeometry, CoatPainter, CoatStyle } from "./types";
