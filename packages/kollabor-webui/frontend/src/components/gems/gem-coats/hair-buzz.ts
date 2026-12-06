import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.06, lie: 0.2, sway: 0.02, clump: 0, fall: 0, bangs: 1, gloss: 0.2, dark: 0.65, tip: 0.05, hairline: 0.4, back: 0.25, strip: 0 } as const;

/** Buzz hair: authored recipe, fit and shared-shader paint adapter. */
export const hairBuzz: CoatDefinition<"buzz"> = {
  id: "buzz",
  label: "Buzz",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
