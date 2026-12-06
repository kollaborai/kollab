import type { CoatDefinition } from "./types.ts";

const style = { mode: 2, length: 0.23, lie: 0.3, sway: 0.3, clump: 0, fall: 0, bangs: 1, gloss: 0.15, dark: 0, tip: 0.25, hairline: 0, back: 0, strip: 0 } as const;

/** Plush fur: authored recipe, fit and shared-shader paint adapter. */
export const furPlush: CoatDefinition<"plush"> = {
  id: "plush",
  label: "Plush",
  slot: "fur",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
