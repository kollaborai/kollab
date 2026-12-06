import type { GemCutVariant } from "./types.ts";

export const cushion: GemCutVariant = {
  id: "cushion",
  label: "Cushion",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { cushion: 1 },
  paint: (shapes) => shapes.map((shape) => cushion.fit[shape] ?? 0),
};
