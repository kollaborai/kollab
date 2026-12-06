// Run: node --test tests/issue-1674-appearance-rebase.test.ts (Node 24 strips the types).
import assert from "node:assert/strict";
import test from "node:test";
import { ApiError, isAppearanceConflictError, mascotAssetPath, type GemAppearance } from "../src/api.ts";
import { rebaseGemAppearanceDraft } from "../src/components/gems/gem-look.ts";

test("rebases disjoint appearance edits onto the latest revision", () => {
  const base: GemAppearance = {
    revision: "r1",
    season: "auto",
    born: { lapis: { hat: "beret" } },
    gems: { lapis: { face: "smile", hair: "none" } },
  };
  const draft: GemAppearance = {
    ...base,
    gems: { lapis: { face: "kawaii", hair: "none" } },
  };
  const current: GemAppearance = {
    ...base,
    revision: "r2",
    season: "winter",
    gems: { lapis: { face: "smile", hair: "long" } },
  };

  const result = rebaseGemAppearanceDraft(base, draft, current);
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.appearance.revision, "r2");
  assert.equal(result.appearance.season, "winter");
  assert.equal(result.appearance.gems?.lapis.face, "kawaii");
  assert.equal(result.appearance.gems?.lapis.hair, "long");
  assert.deepEqual(result.appearance.born, base.born);
  assert.equal(base.gems?.lapis.face, "smile", "the snapshots remain immutable");
});

test("reports a same-field conflict and keeps the caller's draft untouched", () => {
  const base: GemAppearance = { revision: "r1", gems: { lapis: { face: "smile" } } };
  const draft: GemAppearance = { revision: "r1", gems: { lapis: { face: "kawaii" } } };
  const current: GemAppearance = { revision: "r2", gems: { lapis: { face: "drowsy" } } };

  assert.deepEqual(rebaseGemAppearanceDraft(base, draft, current), {
    ok: false,
    conflicts: ["gems[lapis].face"],
  });
  assert.equal(draft.gems?.lapis.face, "kawaii");
});

test("merges distinct character slots and reports conflicting edits to one slot", () => {
  const base: GemAppearance = {
    gems: { lapis: { partsByCharacter: { "local.clay-walker": { headwear: "local.clay-cap" } } } },
  };
  const draft: GemAppearance = {
    gems: { lapis: { partsByCharacter: { "local.clay-walker": { headwear: "local.clay-cap", eyewear: null } } } },
  };
  const current: GemAppearance = {
    revision: "r2",
    gems: { lapis: { partsByCharacter: { "local.clay-walker": { headwear: "local.clay-cap", clothing: "local.apron" } } } },
  };
  const merged = rebaseGemAppearanceDraft(base, draft, current);
  assert.equal(merged.ok, true);
  if (merged.ok) {
    assert.deepEqual(merged.appearance.gems?.lapis.partsByCharacter?.["local.clay-walker"], {
      headwear: "local.clay-cap",
      eyewear: null,
      clothing: "local.apron",
    });
  }

  const conflicting = rebaseGemAppearanceDraft(base, draft, {
    ...current,
    gems: { lapis: { partsByCharacter: { "local.clay-walker": { headwear: "local.other-hat", eyewear: "local.glasses" } } } },
  });
  assert.deepEqual(conflicting, {
    ok: false,
    conflicts: ["gems[lapis].partsByCharacter[local.clay-walker].eyewear"],
  });
});

test("preserves unchanged missing references and accepts the same concurrent value", () => {
  const base: GemAppearance = { revision: "r1", gems: { lapis: { hat: "local.missing-hat" } } };
  const draft: GemAppearance = { revision: "r1", gems: { lapis: { hat: "local.other-hat" } } };
  const current: GemAppearance = { revision: "r2", gems: { lapis: { hat: "local.other-hat", face: "smile" } } };
  const result = rebaseGemAppearanceDraft(base, draft, current);
  assert.equal(result.ok, true);
  if (result.ok) {
    assert.equal(result.appearance.gems?.lapis.hat, "local.other-hat");
    assert.equal(result.appearance.gems?.lapis.face, "smile");
  }

  const untouched: GemAppearance = { revision: "r1", gems: { lapis: { hat: "local.missing-hat" } } };
  assert.deepEqual(rebaseGemAppearanceDraft(untouched, untouched, current), { ok: true, appearance: current });
});

test("recognizes only the stable appearance conflict response", () => {
  assert.equal(isAppearanceConflictError(new ApiError("stale", 409, { code: "appearance_conflict" })), true);
  assert.equal(isAppearanceConflictError(new ApiError("stale", 409, { detail: { code: "appearance_conflict" } })), true);
  assert.equal(isAppearanceConflictError(new ApiError("stale", 409, { detail: "appearance_conflict" })), true);
  assert.equal(isAppearanceConflictError(new ApiError("stale", 409, { code: "other_conflict" })), false);
  assert.equal(isAppearanceConflictError(new ApiError("bad", 400, { code: "appearance_conflict" })), false);
  assert.equal(isAppearanceConflictError(new Error("stale")), false);
});

test("mascot assets use authenticated engine-owned role paths", () => {
  assert.equal(mascotAssetPath("local.clay-walker", "sha256:a/b", "model"), "/agents/mascots/local.clay-walker/sha256%3Aa%2Fb/model");
  assert.equal(mascotAssetPath("local.hamburger-hat", "rev-1", "poster"), "/agents/mascots/local.hamburger-hat/rev-1/poster");
  assert.throws(() => mascotAssetPath("", "rev-1", "model"), /Invalid mascot asset reference/);
  assert.throws(() => mascotAssetPath("id", "rev-1", "../../file" as "model"), /Invalid mascot asset reference/);
});
