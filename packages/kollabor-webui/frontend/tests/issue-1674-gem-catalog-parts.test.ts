import assert from "node:assert/strict";
import test from "node:test";
import { catalogGemMascotParts } from "../src/components/agents/avatar-model.ts";
import type { ResolvedMascotSelection } from "../src/components/agents/mascot-catalog.tsx";
import type { GemOverlayPart, GemCoatPart } from "../src/components/gems/gem-parts.ts";

const overlay = (slot: GemOverlayPart["slot"], profile: GemOverlayPart["profile"]): GemOverlayPart => ({
  schemaVersion: 1,
  kind: "part",
  id: `local.${slot}`,
  label: slot,
  slot,
  profile,
  visual: {
    format: "overlay2d",
    ...(slot === "headwear" ? { fit: { band: 0.6, fit: 0.5, rise: 0.4, coat: "perch" as const } } : {}),
    poses: { default: [{ shape: "ellipse", cx: 0.5, cy: 0.5, rx: 0.2, ry: 0.2, fill: "#ff8800" }] },
  },
});

const coat = (slot: GemCoatPart["slot"], preset: string): GemCoatPart => ({
  schemaVersion: 1,
  kind: "part",
  id: `local.${slot}`,
  label: slot,
  slot,
  profile: "gem.coat.v1",
  visual: { format: "coat", preset },
});

function selection(parts: Record<string, { status: string; id?: string; manifest?: unknown }>): ResolvedMascotSelection {
  return { parts } as unknown as ResolvedMascotSelection;
}

test("resolved Gem catalog overlays and coats reach GemAvatar-compatible props", () => {
  const face = overlay("face", "gem.face.v1");
  const eyes = overlay("eyes", "gem.face.v1");
  const headwear = overlay("headwear", "gem.crown.v1");
  const eyewear = overlay("eyewear", "gem.face.v1");
  const hair = coat("hair", "short");
  const fur = coat("fur", "short");
  const selected = selection(Object.fromEntries(Object.entries({ face, eyes, headwear, eyewear, hair, fur }).map(([slot, manifest]) => [
    slot,
    { status: "selected", id: manifest.id, manifest },
  ])));

  assert.deepEqual(catalogGemMascotParts(selected, undefined, undefined), {
    face, eyes, headwear, eyewear, hair, fur,
  });
});

test("explicit Gem parts win; an explicit hat suppresses only catalog headwear", () => {
  const face = overlay("face", "gem.face.v1");
  const headwear = overlay("headwear", "gem.crown.v1");
  const explicitFace = overlay("face", "gem.face.v1");
  const selected = selection({
    face: { status: "selected", id: face.id, manifest: face },
    headwear: { status: "selected", id: headwear.id, manifest: headwear },
  });

  assert.equal(catalogGemMascotParts(selected, { face: explicitFace }, undefined)?.face, explicitFace);
  assert.equal(catalogGemMascotParts(selected, undefined, "tophat")?.headwear, undefined);
  assert.equal(catalogGemMascotParts(selected, undefined, "auto")?.headwear, undefined);
  // `Avatar` passes the saved Gem look's picked hat through the same precedence argument.
  assert.equal(catalogGemMascotParts(selected, undefined, "fedora")?.headwear, undefined);
  assert.equal(catalogGemMascotParts(selected, undefined, undefined)?.headwear, headwear);
});

test("None, missing and incompatible catalog choices do not replace Gem defaults", () => {
  const selected = selection({
    face: { status: "none" },
    eyes: { status: "missing", id: "local.removed-eyes" },
    headwear: { status: "incompatible", id: "local.other-hat" },
    hair: { status: "default" },
  });
  assert.deepEqual(catalogGemMascotParts(selected, undefined, undefined), {});
  assert.equal(selected.parts.face?.status, "none");
  assert.deepEqual(selected.parts.eyes, { status: "missing", id: "local.removed-eyes" });
});

test("invalid overlays and unknown coat recipes are ignored", () => {
  const badOverlay = { ...overlay("face", "gem.face.v1"), visual: { format: "overlay2d", poses: {} } };
  const badCoat = coat("hair", "not-a-shipped-recipe");
  assert.deepEqual(catalogGemMascotParts(selection({
    face: { status: "selected", manifest: badOverlay },
    hair: { status: "selected", manifest: badCoat },
  }), undefined, undefined), {});
});
