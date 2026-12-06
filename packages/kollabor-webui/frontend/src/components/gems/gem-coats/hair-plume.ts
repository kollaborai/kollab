import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.72, lie: 0.25, sway: 0.3, clump: 0, fall: 0, bangs: 0.75, gloss: 0.25, dark: 0.6, tip: 0.1, hairline: 0.65, back: 0, strip: 0 } as const;

/** Plume hair: authored recipe, fit and shared-shader paint adapter. */
export const hairPlume: CoatDefinition<"plume"> = {
  id: "plume",
  label: "Plume",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
