import type { EyeVariant } from "./types.ts";

export const triclops: EyeVariant = {
  id: "triclops",
  label: "Third Eye",
  slot: "eyes",
  profile: "gem.face.v1",
  format: "overlay2d",
  fit: { anchor: "measured-face", expressionAware: true },
  paint: (sharedPainter) => sharedPainter(),
};
