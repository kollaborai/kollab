import type { EyeVariant } from "./types.ts";

export const pixel: EyeVariant = {
  id: "pixel",
  label: "Pixel",
  slot: "eyes",
  profile: "gem.face.v1",
  format: "overlay2d",
  fit: { anchor: "measured-face", expressionAware: true },
  paint: (sharedPainter) => sharedPainter(),
};
