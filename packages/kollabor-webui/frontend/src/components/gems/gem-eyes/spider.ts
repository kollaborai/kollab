import type { EyeVariant } from "./types.ts";

export const spider: EyeVariant = {
  id: "spider",
  label: "Spider",
  slot: "eyes",
  profile: "gem.face.v1",
  format: "overlay2d",
  fit: { anchor: "measured-face", expressionAware: true },
  paint: (sharedPainter) => sharedPainter(),
};
