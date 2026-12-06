import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.6, lie: 0.1, sway: 0.05, clump: 0.8, fall: 0, bangs: 1, gloss: 0.25, dark: 0.6, tip: 0.08, hairline: 0.3, back: 0.7, strip: 0.32 } as const;

/** Mohawk hair: authored recipe, fit and shared-shader paint adapter. */
export const hairMohawk: CoatDefinition<"mohawk"> = {
  id: "mohawk",
  label: "Mohawk",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
