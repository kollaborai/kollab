import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.5, lie: 0.65, sway: 0.1, clump: 0.7, fall: 0, bangs: 1, gloss: 0.3, dark: 0.6, tip: 0.08, hairline: 0.45, back: 0, strip: 0.45 } as const;

/** Quiff hair: authored recipe, fit and shared-shader paint adapter. */
export const hairQuiff: CoatDefinition<"quiff"> = {
  id: "quiff",
  label: "Quiff",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
