import type { GemCutVariant } from "./types.ts";

export const octahedron: GemCutVariant = {
  id: "octahedron",
  label: "Octahedron",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { octa: 1 },
  paint: (shapes) => shapes.map((shape) => octahedron.fit[shape] ?? 0),
};
