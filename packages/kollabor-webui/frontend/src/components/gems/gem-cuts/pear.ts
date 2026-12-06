import type { GemCutVariant } from "./types.ts";

export const pear: GemCutVariant = {
  id: "pear",
  label: "Pear",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { pear: 1 },
  paint: (shapes) => shapes.map((shape) => pear.fit[shape] ?? 0),
};
