import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.25, lie: 0, sway: 0.14, clump: 0, fall: 0, bangs: 1, gloss: 0.2, dark: 0.6, tip: 0.1, hairline: 0.35, back: 0.45, strip: 0 } as const;

/** Halo hair: authored recipe, fit and shared-shader paint adapter. */
export const hairHalo: CoatDefinition<"halo"> = {
  id: "halo",
  label: "Halo",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
