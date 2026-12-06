import type { EyeVariant } from "./types.ts";

export const drowsy: EyeVariant = {
  id: "drowsy",
  label: "Drowsy",
  slot: "eyes",
  profile: "gem.face.v1",
  format: "overlay2d",
  fit: { anchor: "measured-face", expressionAware: true },
  paint: (sharedPainter) => sharedPainter(),
};
