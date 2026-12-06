import type { EyeVariant } from "./types.ts";

export const smile: EyeVariant = {
  id: "smile",
  label: "Smile",
  slot: "eyes",
  profile: "gem.face.v1",
  format: "overlay2d",
  fit: { anchor: "measured-face", expressionAware: true },
  paint: (sharedPainter) => sharedPainter(),
};
