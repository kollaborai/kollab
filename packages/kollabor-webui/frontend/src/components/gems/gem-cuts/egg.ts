import type { GemCutVariant } from "./types.ts";

export const egg: GemCutVariant = {
  id: "egg",
  label: "Egg",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { pear: 0.45, dome: 0.55 },
  paint: (shapes) => shapes.map((shape) => egg.fit[shape] ?? 0),
};
