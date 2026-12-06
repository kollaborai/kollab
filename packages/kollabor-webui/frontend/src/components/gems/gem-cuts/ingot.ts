import type { GemCutVariant } from "./types.ts";

export const ingot: GemCutVariant = {
  id: "ingot",
  label: "Ingot",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { ingot: 1 },
  paint: (shapes) => shapes.map((shape) => ingot.fit[shape] ?? 0),
};
