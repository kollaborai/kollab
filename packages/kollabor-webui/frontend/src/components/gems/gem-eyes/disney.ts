import type { EyeVariant } from "./types.ts";

export const disney: EyeVariant = {
  id: "disney",
  label: "Storybook",
  slot: "eyes",
  profile: "gem.face.v1",
  format: "overlay2d",
  fit: { anchor: "measured-face", expressionAware: true },
  paint: (sharedPainter) => sharedPainter(),
};
