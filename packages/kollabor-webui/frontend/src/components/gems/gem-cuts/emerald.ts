import type { GemCutVariant } from "./types.ts";

export const emerald: GemCutVariant = {
  id: "emerald",
  label: "Emerald",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { emerald: 1 },
  paint: (shapes) => shapes.map((shape) => emerald.fit[shape] ?? 0),
};
