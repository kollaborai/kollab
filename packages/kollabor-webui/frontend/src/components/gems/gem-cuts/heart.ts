import type { GemCutVariant } from "./types.ts";

export const heart: GemCutVariant = {
  id: "heart",
  label: "Heart",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { heart: 1 },
  paint: (shapes) => shapes.map((shape) => heart.fit[shape] ?? 0),
};
