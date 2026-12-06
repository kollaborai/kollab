import { brilliant } from "./brilliant.ts";
import { cushion } from "./cushion.ts";
import { emerald } from "./emerald.ts";
import { crystal } from "./crystal.ts";
import { sphere } from "./sphere.ts";
import { cabochon } from "./cabochon.ts";
import { egg } from "./egg.ts";
import { pear } from "./pear.ts";
import { trillion } from "./trillion.ts";
import { heart } from "./heart.ts";
import { hopper } from "./hopper.ts";
import { hex } from "./hex.ts";
import { ingot } from "./ingot.ts";
import { octahedron } from "./octahedron.ts";
import { cloud } from "./cloud.ts";
import { person } from "./person.ts";

import type { GemCut } from "../gem-specs.ts";
import type { GemCutVariant } from "./types.ts";

export const GEM_CUT_MODULES: Readonly<Record<GemCut, GemCutVariant>> = {
  brilliant,
  cushion,
  emerald,
  crystal,
  sphere,
  cabochon,
  egg,
  pear,
  trillion,
  heart,
  hopper,
  hex,
  ingot,
  octahedron,
  cloud,
  person,
};
