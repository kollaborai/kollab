import type { CoatDefinition } from "./types.ts";

const style = { mode: 2, length: 0.62, lie: 1.5, sway: 0.45, clump: 0.2, fall: 0.55, bangs: 1, gloss: 0.1, dark: 0.15, tip: 0.2, hairline: 0, back: 0, strip: 0 } as const;

/** Flowing fur: authored recipe, fit and shared-shader paint adapter. */
export const furFlowing: CoatDefinition<"flowing"> = {
  id: "flowing",
  label: "Flowing",
  slot: "fur",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
