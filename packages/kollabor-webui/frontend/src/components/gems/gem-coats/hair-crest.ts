import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.38, lie: 0.1, sway: 0.08, clump: 0.6, fall: 0, bangs: 1, gloss: 0.25, dark: 0.6, tip: 0.08, hairline: 0.62, back: 0.1, strip: 0.22 } as const;

/** Crest hair: authored recipe, fit and shared-shader paint adapter. */
export const hairCrest: CoatDefinition<"crest"> = {
  id: "crest",
  label: "Crest",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
