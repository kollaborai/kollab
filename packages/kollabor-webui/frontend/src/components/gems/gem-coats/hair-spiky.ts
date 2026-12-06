import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.3, lie: 0.4, sway: 0.07, clump: 0.9, fall: 0, bangs: 1, gloss: 0.25, dark: 0.65, tip: 0.1, hairline: 0.71, back: 0, strip: 0.6 } as const;

/** Spiky hair: authored recipe, fit and shared-shader paint adapter. */
export const hairSpiky: CoatDefinition<"spiky"> = {
  id: "spiky",
  label: "Spiky",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
