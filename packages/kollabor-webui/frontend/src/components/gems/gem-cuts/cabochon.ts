import type { GemCutVariant } from "./types.ts";

export const cabochon: GemCutVariant = {
  id: "cabochon",
  label: "Cabochon",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { cabochon: 1 },
  paint: (shapes) => shapes.map((shape) => cabochon.fit[shape] ?? 0),
};
