import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.6, lie: 1.2, sway: 0.25, clump: 0.2, fall: 0.8, bangs: 0.22, gloss: 0.3, dark: 0.65, tip: 0.05, hairline: 0.48, back: 1.0, strip: 0, curl: 0.5, curlCycles: 2.5 } as const;

/** Mane hair: authored recipe, fit and shared-shader paint adapter. */
export const hairMane: CoatDefinition<"mane"> = {
  id: "mane",
  label: "Soft Waves",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
