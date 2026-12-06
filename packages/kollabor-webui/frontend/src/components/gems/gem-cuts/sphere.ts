import type { GemCutVariant } from "./types.ts";

export const sphere: GemCutVariant = {
  id: "sphere",
  label: "Sphere",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { dome: 1 },
  paint: (shapes) => shapes.map((shape) => sphere.fit[shape] ?? 0),
};
