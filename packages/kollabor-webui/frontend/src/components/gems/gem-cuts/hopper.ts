import type { GemCutVariant } from "./types.ts";

export const hopper: GemCutVariant = {
  id: "hopper",
  label: "Hopper",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { hopper: 1 },
  paint: (shapes) => shapes.map((shape) => hopper.fit[shape] ?? 0),
};
