import type { EyeVariant } from "./types.ts";

export const hollow: EyeVariant = {
  id: "hollow",
  label: "Hollow",
  slot: "eyes",
  profile: "gem.face.v1",
  format: "overlay2d",
  fit: { anchor: "measured-face", expressionAware: true },
  paint: (sharedPainter) => sharedPainter(),
};
