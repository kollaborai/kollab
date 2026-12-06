import type { GemCut } from "../gem-specs";
import type { Shape } from "../gem-blob";

export type GemCutVariant = {
  id: GemCut;
  label: string;
  slot: "body";
  profile: "gem.cut.v1";
  format: "mesh3d";
  fit: Partial<Record<Shape, number>>;
  paint: (shapes: readonly Shape[]) => number[];
};
