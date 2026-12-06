import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.36, lie: 4.5, sway: 0.12, clump: 0, fall: 1.3, bangs: 1, gloss: 0.35, dark: 0.65, tip: 0.05, hairline: 0.3, back: 0.9, strip: 0 } as const;

/** Page hair: authored recipe, fit and shared-shader paint adapter. */
export const hairPage: CoatDefinition<"page"> = {
  id: "page",
  label: "Page",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
