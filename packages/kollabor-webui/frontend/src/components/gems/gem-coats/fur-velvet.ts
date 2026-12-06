import type { CoatDefinition } from "./types.ts";

const style = { mode: 2, length: 0.05, lie: 0.3, sway: 0.1, clump: 0, fall: 0, bangs: 1, gloss: 0.15, dark: 0, tip: 0.2, hairline: 0, back: 0, strip: 0 } as const;

/** Velvet fur: authored recipe, fit and shared-shader paint adapter. */
export const furVelvet: CoatDefinition<"velvet"> = {
  id: "velvet",
  label: "Velvet",
  slot: "fur",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
