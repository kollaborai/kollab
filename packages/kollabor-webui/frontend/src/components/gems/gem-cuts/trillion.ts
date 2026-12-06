import type { GemCutVariant } from "./types.ts";

export const trillion: GemCutVariant = {
  id: "trillion",
  label: "Trillion",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { trillion: 1 },
  paint: (shapes) => shapes.map((shape) => trillion.fit[shape] ?? 0),
};
