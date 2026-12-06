import type { GemCutVariant } from "./types.ts";

export const brilliant: GemCutVariant = {
  id: "brilliant",
  label: "Brilliant",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { brilliant: 1 },
  paint: (shapes) => shapes.map((shape) => brilliant.fit[shape] ?? 0),
};
