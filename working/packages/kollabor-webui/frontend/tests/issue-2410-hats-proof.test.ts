import assert from "node:assert/strict";
import test from "node:test";
// @ts-ignore: Node loads the proof helper directly without a TypeScript declaration.
import { assertHatGalleryEvidence, HAT_PROOF_HATS } from "./issue-2410-hats-proof-checks.mjs";

const completeEvidence = () => ({
  light: true,
  hats: HAT_PROOF_HATS.map(({ id, label }) => ({ id, label, hasCanvas: true, hasPixels: true })),
});

test("the #2410 browser proof requires the light gallery and all seven rendered hats", () => {
  assert.deepEqual(
    HAT_PROOF_HATS.map(({ id }) => id),
    ["bunny", "tiara", "liberty", "sailor", "chef", "propeller", "santa"],
  );
  assert.doesNotThrow(() => assertHatGalleryEvidence(completeEvidence()));

  const missingHat = completeEvidence();
  missingHat.hats = missingHat.hats.filter(({ id }) => id !== "santa");
  assert.throws(() => assertHatGalleryEvidence(missingHat), /Santa/);

  const darkGallery = completeEvidence();
  darkGallery.light = false;
  assert.throws(() => assertHatGalleryEvidence(darkGallery), /Light/);

  const blankHat = completeEvidence();
  blankHat.hats.find(({ id }) => id === "bunny").hasPixels = false;
  assert.throws(() => assertHatGalleryEvidence(blankHat), /Bunny Ears/);
});
