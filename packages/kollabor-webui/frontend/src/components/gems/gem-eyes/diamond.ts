import type { EyeVariant } from "./types";

export const diamond: EyeVariant = {
  id: "diamond",
  label: "Diamond",
  slot: "eyes",
  profile: "gem.face.v1",
  format: "overlay2d",
  fit: { anchor: "measured-face", expressionAware: true },
  paint: (sharedPainter) => sharedPainter(),
};
