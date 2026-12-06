import type { CoatDefinition } from "./types.ts";

const style = { mode: 1, length: 0.3, lie: 0.4, sway: 0.05, clump: 0.15, fall: 0, bangs: 1, gloss: 0.2, dark: 0.65, tip: 0.05, hairline: 0.55, back: 0.15, strip: 0, curl: 1, curlCycles: 2.5 } as const;

/** Crop hair: authored recipe, fit and shared-shader paint adapter. */
export const hairCrop: CoatDefinition<"crop"> = {
  id: "crop",
  label: "Tight Coils",
  slot: "hair",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
