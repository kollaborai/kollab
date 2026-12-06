import type { CoatDefinition } from "./types.ts";

const style = { mode: 2, length: 0.48, lie: 1.2, sway: 0.35, clump: 0.25, fall: 0.5, bangs: 1, gloss: 0.1, dark: 0.15, tip: 0.2, hairline: 0, back: 0, strip: 0 } as const;

/** Long fur: authored recipe, fit and shared-shader paint adapter. */
export const furLong: CoatDefinition<"long"> = {
  id: "long",
  label: "Long",
  slot: "fur",
  profile: "gem.coat.v1",
  format: "coat",
  fit: { crown: style.length / Math.hypot(1, style.lie), press: 0.12 * style.length },
  style,
  paint(painter, coat, body, color, gem, band, override) {
    painter(coat, body, override ?? style, color, gem, band);
  },
};
