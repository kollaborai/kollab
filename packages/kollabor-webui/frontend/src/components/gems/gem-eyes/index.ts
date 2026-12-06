import { pill } from "./pill.ts";
import { gleam } from "./gleam.ts";
import { bean } from "./bean.ts";
import { smile } from "./smile.ts";
import { drowsy } from "./drowsy.ts";
import { dot } from "./dot.ts";
import { disney } from "./disney.ts";
import { kawaii } from "./kawaii.ts";
import { diamond } from "./diamond.ts";
import { heart } from "./heart.ts";
import { triclops } from "./triclops.ts";
import { shades } from "./shades.ts";
import { visor } from "./visor.ts";
import { googly } from "./googly.ts";
import { pixel } from "./pixel.ts";
import { lantern } from "./lantern.ts";
import { hollow } from "./hollow.ts";
import { buttons } from "./buttons.ts";
import { spider } from "./spider.ts";
import { coal } from "./coal.ts";
import { sparkle } from "./sparkle.ts";

import type { EyeStyle } from "../gem-face.ts";
import type { EyeVariant } from "./types.ts";

export const GEM_EYES: Readonly<Record<EyeStyle, EyeVariant>> = {
  pill,
  gleam,
  bean,
  smile,
  drowsy,
  dot,
  disney,
  kawaii,
  diamond,
  heart,
  triclops,
  shades,
  visor,
  googly,
  pixel,
  lantern,
  hollow,
  buttons,
  spider,
  coal,
  sparkle,
};
