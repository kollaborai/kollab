import type { CoatVisual, MascotCharacterManifest, MascotPartManifest } from "./types";

/** Bounds are the shared gem coat controls; unknown and out-of-range knobs are rejected. */
export const COAT_KNOB_RANGES = {
  dark: [0, 1],
  tip: [0, 1],
  length: [0.05, 0.8],
  lie: [0, 5],
  sway: [0, 1],
  clump: [0, 1],
  fall: [0, 2],
  bangs: [0, 1],
  gloss: [0, 1],
  hairline: [0, 1],
  back: [0, 1.2],
  strip: [0, 0.6],
} as const;

export function isValidCoatVisual(visual: CoatVisual): boolean {
  if (typeof visual.preset !== "string" || !/^[a-z0-9][a-z0-9._-]{0,63}$/i.test(visual.preset)) return false;
  if (visual.color !== undefined && visual.color !== "gem"
    && (!Array.isArray(visual.color) || visual.color.length !== 3
      || !visual.color.every((channel) => Number.isInteger(channel) && channel >= 0 && channel <= 255))) return false;
  if (visual.knobs === undefined) return true;
  const knobs = Object.entries(visual.knobs);
  return knobs.length <= Object.keys(COAT_KNOB_RANGES).length && knobs.every(([key, value]) => {
    const range = COAT_KNOB_RANGES[key as keyof typeof COAT_KNOB_RANGES];
    return !!range && typeof value === "number" && Number.isFinite(value) && value >= range[0] && value <= range[1];
  });
}

/** A wearable only enters the scene when the character declares the exact slot/profile/format. */
export function isCompatiblePart(character: MascotCharacterManifest, slotName: string, part: MascotPartManifest): boolean {
  const slot = character.slots?.[slotName];
  if (!slot || part.slot !== slotName || part.profile !== slot.profile || part.visual.format !== slot.format) return false;
  if (slot.format === "coat") return isValidCoatVisual(part.visual as CoatVisual);
  if (slot.format === "mesh3d") return typeof slot.anchor === "string" && slot.anchor.length > 0;
  if (slot.format === "skinnedMesh3d") return typeof slot.skin === "string" && slot.skin.length > 0;
  return slot.format === "overlay2d" && slot.anchor.length > 0;
}
