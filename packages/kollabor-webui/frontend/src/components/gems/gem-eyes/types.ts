import type { EyeStyle } from "../gem-face.ts";

export type EyeVariant = {
  id: EyeStyle;
  label: string;
  slot: "eyes";
  profile: "gem.face.v1";
  format: "overlay2d";
  fit: { anchor: "measured-face"; expressionAware: true };
  paint: <T>(sharedPainter: () => T) => T;
};
