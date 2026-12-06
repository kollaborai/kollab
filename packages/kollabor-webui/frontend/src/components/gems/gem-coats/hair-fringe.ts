import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.33, lie: 3.5, sway: 0.1, clump: 0.1, fall: 0.2, bangs: 1, gloss: 0.3, dark: 0.65, tip: 0.05, hairline: 0.25, back: 0.1, strip: 0 } as const;

/** Fringe hair: authored recipe, fit and shared-shader paint adapter. */
export const hairFringe: CoatDefinition<"fringe"> = {
  id: "fringe",
  label: "Fringe",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
