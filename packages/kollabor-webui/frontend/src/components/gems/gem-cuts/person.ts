import type { GemCutVariant } from "./types.ts";

export const person: GemCutVariant = {
  id: "person",
  label: "Person",
  slot: "body",
  profile: "gem.cut.v1",
  format: "mesh3d",
  fit: { person: 1 },
  paint: (shapes) => shapes.map((shape) => person.fit[shape] ?? 0),
};
