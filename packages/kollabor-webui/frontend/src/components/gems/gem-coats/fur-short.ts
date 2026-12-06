import type { CoatDefinition } from "./types.ts";

const style = { mode: 2, length: 0.16, lie: 0.3, sway: 0.35, clump: 0, fall: 0, bangs: 1, gloss: 0.15, dark: 0, tip: 0.25, hairline: 0, back: 0, strip: 0 } as const;

/** Short fur: authored recipe, fit and shared-shader paint adapter. */
export const furShort: CoatDefinition<"short"> = {
  id: "short",
  label: "Short",
  slot: "fur",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
