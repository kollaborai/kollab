export const HAT_PROOF_HATS = Object.freeze([
  { id: "bunny", label: "Bunny Ears" },
  { id: "tiara", label: "Glitter Tiara" },
  { id: "liberty", label: "Liberty Crown" },
  { id: "sailor", label: "Sailor" },
  { id: "chef", label: "Chef" },
  { id: "propeller", label: "Propeller" },
  { id: "santa", label: "Santa" },
]);

export function assertHatGalleryEvidence(evidence) {
  if (evidence?.light !== true) throw new Error("The hat gallery is not in Light mode.");
  if (!Array.isArray(evidence.hats)) throw new Error("The hat gallery did not render.");

  for (const expected of HAT_PROOF_HATS) {
    const actual = evidence.hats.find((hat) => hat?.id === expected.id);
    if (!actual) throw new Error(`The hat gallery is missing ${expected.label}.`);
    if (actual.label !== expected.label) throw new Error(`${expected.label} is not labeled in the hat gallery.`);
    if (actual.hasCanvas !== true) throw new Error(`${expected.label} has no rendered canvas.`);
    if (actual.hasPixels !== true) throw new Error(`${expected.label} canvas is blank.`);
  }
}
