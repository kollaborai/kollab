import type { EyeVariant } from "./types";

export const sparkle: EyeVariant = {
  id: "sparkle",
  label: "Sparkle",
  slot: "eyes",
  profile: "gem.face.v1",
  format: "overlay2d",
  fit: { anchor: "measured-face", expressionAware: true },
  paint: (sharedPainter) => sharedPainter(),
};
