import type { GemCutVariant } from "./types.ts";

export const crystal: GemCutVariant = {
  id: "crystal",
  label: "Crystal",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { crystal: 1 },
  paint: (shapes) => shapes.map((shape) => crystal.fit[shape] ?? 0),
};
