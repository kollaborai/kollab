import type { GemCutVariant } from "./types.ts";

export const cloud: GemCutVariant = {
  id: "cloud",
  label: "Cloud",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { cloud: 1 },
  paint: (shapes) => shapes.map((shape) => cloud.fit[shape] ?? 0),
};
