import type { GemCutVariant } from "./types.ts";

export const hex: GemCutVariant = {
  id: "hex",
  label: "Hex",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { hex: 1 },
  paint: (shapes) => shapes.map((shape) => hex.fit[shape] ?? 0),
};
