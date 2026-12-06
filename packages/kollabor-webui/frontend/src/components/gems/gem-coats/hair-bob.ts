import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.38, lie: 2.8, sway: 0.12, clump: 0, fall: 0.8, bangs: 0.4, gloss: 0.3, dark: 0.65, tip: 0.05, hairline: 0.4, back: 0.5, strip: 0, curl: 0.7, curlCycles: 2 } as const;

/** Bob hair: authored recipe, fit and shared-shader paint adapter. */
export const hairBob: CoatDefinition<"bob"> = {
  id: "bob",
  label: "Loose Curls",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
