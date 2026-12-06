import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.2, lie: 2.2, sway: 0.1, clump: 0, fall: 0, bangs: 1, gloss: 0.3, dark: 0.65, tip: 0.05, hairline: 0.42, back: 0.3, strip: 0 } as const;

/** Short hair: authored recipe, fit and shared-shader paint adapter. */
export const hairShort: CoatDefinition<"short"> = {
  id: "short",
  label: "Short",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
