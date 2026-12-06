import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.55, lie: 1.6, sway: 0.2, clump: 0.15, fall: 1, bangs: 0.3, gloss: 0.3, dark: 0.65, tip: 0.05, hairline: 0.42, back: 0.7, strip: 0 } as const;

/** Long hair: authored recipe, fit and shared-shader paint adapter. */
export const hairLong: CoatDefinition<"long"> = {
  id: "long",
  label: "Long",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
