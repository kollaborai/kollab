// Run: node --test tests/appearance-rebase-2629.test.ts (Node 24 strips the types).
import assert from "node:assert/strict";
import test from "node:test";
import { ApiError, isAppearanceConflictError, mascotAssetPath, type GemAppearance } from "../src/api.ts";
import * as look from "../src/components/gems/gem-look.ts";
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
  assert.equal(result.revision, "r2");
  assert.equal(result.season, "winter");
  assert.equal(result.gems?.lapis.face, "kawaii");
  assert.equal(result.gems?.lapis.hair, "long");
  assert.deepEqual(result.born, base.born);
  assert.equal(base.gems?.lapis.face, "smile", "the snapshots remain immutable");
});

test("same field conflict keeps the draft and requires another save", async () => {
  const base: GemAppearance = { revision: "r1", gems: { lapis: { face: "smile" } } };
  const draft: GemAppearance = { revision: "r1", gems: { lapis: { face: "kawaii" } } };
  const current: GemAppearance = { revision: "r2", gems: { lapis: { face: "drowsy" } } };

  const writes: string[] = [];
  const api = {
    async saveGemAppearance(value: GemAppearance) {
      writes.push(value.revision!);
      if (value.revision === "r1") throw new ApiError("stale", 409, { code: "appearance_conflict" });
      return value;
    },
    async getGemAppearance() { return current; },
  };
  assert.equal(typeof look.saveGemAppearanceDraft, "function");
  const result = await look.saveGemAppearanceDraft(api, base, draft);
  assert.equal(result.conflict, true);
  assert.deepEqual(writes, ["r1"]);
  assert.equal(result.base.revision, "r2");
  assert.equal(result.draft.gems?.lapis.face, "kawaii");
  const confirmed = await look.saveGemAppearanceDraft(api, result.base, result.draft);
  assert.equal(confirmed.conflict, false);
  assert.deepEqual(writes, ["r1", "r2"]);
});

test("merges distinct character slots while keeping the editor draft", () => {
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
  assert.deepEqual(merged.gems?.lapis.partsByCharacter?.["local.clay-walker"], {
    headwear: "local.clay-cap",
    eyewear: null,
    clothing: "local.apron",
  });

  // Both changed eyewear: the editor's empty slot wins; the headwear only the other window changed stays its pick.
  const both = rebaseGemAppearanceDraft(base, draft, {
    ...current,
    gems: { lapis: { partsByCharacter: { "local.clay-walker": { headwear: "local.other-hat", eyewear: "local.glasses" } } } },
  });
  assert.deepEqual(both.gems?.lapis.partsByCharacter?.["local.clay-walker"], { headwear: "local.other-hat", eyewear: null });
});

test("preserves unchanged missing references and accepts the same concurrent value", () => {
  const base: GemAppearance = { revision: "r1", gems: { lapis: { hat: "local.missing-hat" } } };
  const draft: GemAppearance = { revision: "r1", gems: { lapis: { hat: "local.other-hat" } } };
  const current: GemAppearance = { revision: "r2", gems: { lapis: { hat: "local.other-hat", face: "smile" } } };
  const result = rebaseGemAppearanceDraft(base, draft, current);
  assert.equal(result.gems?.lapis.hat, "local.other-hat");
  assert.equal(result.gems?.lapis.face, "smile");

  const untouched: GemAppearance = { revision: "r1", gems: { lapis: { hat: "local.missing-hat" } } };
  assert.deepEqual(rebaseGemAppearanceDraft(untouched, untouched, current), current);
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


test("a second 409 fetches the newest revision before the next save", async () => {
  const base: GemAppearance = { revision: "r1", gems: { lapis: { face: "smile", hair: "none" } } };
  const draft: GemAppearance = { revision: "r1", gems: { lapis: { face: "kawaii", hair: "none" } } };
  const r2: GemAppearance = { revision: "r2", gems: { lapis: { face: "smile", hair: "long" } } };
  const r3: GemAppearance = { revision: "r3", gems: { lapis: { face: "smile", hair: "short" } } };
  const writes: string[] = [];
  const reads = [r2, r3];
  const api = {
    async saveGemAppearance(value: GemAppearance) {
      writes.push(value.revision!);
      if (value.revision !== "r3") throw new ApiError("stale", 409, { code: "appearance_conflict" });
      return value;
    },
    async getGemAppearance() { return reads.shift()!; },
  };
  assert.equal(typeof look.saveGemAppearanceDraft, "function");
  const result = await look.saveGemAppearanceDraft(api, base, draft);
  assert.equal(result.conflict, true);
  assert.equal(result.base.revision, "r3");
  assert.equal(result.draft.gems?.lapis.face, "kawaii");
  assert.equal(result.draft.gems?.lapis.hair, "short");
  await look.saveGemAppearanceDraft(api, result.base, result.draft);
  assert.deepEqual(writes, ["r1", "r2", "r3"]);
});

test("different slot changes rebase and save automatically", async () => {
  const base: GemAppearance = { revision: "r1", gems: { lapis: { face: "smile", hair: "none" } } };
  const draft: GemAppearance = { revision: "r1", gems: { lapis: { face: "kawaii", hair: "none" } } };
  const current: GemAppearance = { revision: "r2", gems: { lapis: { face: "smile", hair: "long" } } };
  const writes: GemAppearance[] = [];
  const api = {
    async saveGemAppearance(value: GemAppearance) {
      writes.push(value);
      if (value.revision === "r1") throw new ApiError("stale", 409, { code: "appearance_conflict" });
      return value;
    },
    async getGemAppearance() { return current; },
  };
  assert.equal(typeof look.saveGemAppearanceDraft, "function");
  const result = await look.saveGemAppearanceDraft(api, base, draft);
  assert.equal(result.conflict, false);
  assert.equal(writes[1].revision, "r2");
  assert.deepEqual(writes[1].gems?.lapis, { face: "kawaii", hair: "long" });
});


test("a failed refresh invalidates the stale revision before another save", async () => {
  const base: GemAppearance = { revision: "r1", gems: { lapis: { face: "smile" } } };
  let draft: GemAppearance = { revision: "r1", gems: { lapis: { face: "kawaii" } } };
  const writes: string[] = [];
  let online = false;
  const api = {
    async saveGemAppearance(value: GemAppearance) {
      writes.push(value.revision!);
      if (value.revision === "r1") throw new ApiError("stale", 409, { code: "appearance_conflict" });
      return value;
    },
    async getGemAppearance() {
      if (!online) throw new Error("offline");
      return { revision: "r2", gems: { lapis: { face: "smile" } } };
    },
  };
  const invalidate = () => { draft = { ...draft, revision: undefined }; };
  await assert.rejects(look.saveGemAppearanceDraft(api, base, draft, invalidate), /offline/);
  online = true;
  await look.saveGemAppearanceDraft(api, base, draft, invalidate);
  assert.deepEqual(writes, ["r1", "r2"]);
});


test("same mascot slot conflict keeps the second window's pick", async () => {
  const appearance = (revision: string, headwear: string): GemAppearance => ({
    revision, gems: { lapis: { partsByCharacter: { "kollab.gem": { headwear } } } },
  });
  const base = appearance("r1", "local.cap");
  const draft = appearance("r1", "local.helmet");
  const current = appearance("r2", "local.hat");
  const writes: string[] = [];
  const api = {
    async saveGemAppearance(value: GemAppearance) {
      writes.push(value.revision!);
      throw new ApiError("stale", 409, { code: "appearance_conflict" });
    },
    async getGemAppearance() { return current; },
  };
  const result = await look.saveGemAppearanceDraft(api, base, draft);
  assert.equal(result.conflict, true);
  if (!result.conflict) throw new Error("expected conflict");
  assert.deepEqual(writes, ["r1"]);
  assert.equal(result.base.revision, "r2");
  assert.equal(result.draft.gems?.lapis.partsByCharacter?.["kollab.gem"].headwear, "local.helmet");
});

// Clean-room review round 2, on 53f5bd87e: a pick made while a save is in flight was dropped when the save
// came back with a conflict, because the editor took the conflict's draft whole.
test("a pick made while a save is in flight survives the save's conflict", () => {
  const sent: GemAppearance = { revision: "r1", season: "none", gems: { "lapis": { hat: "party" } } };
  const now: GemAppearance = { ...sent, gems: { "lapis": { hat: "party", eyes: "kawaii" } } };
  const conflict: GemAppearance = { revision: "r3", season: "valentines", gems: { "lapis": { hat: "party" } } };
  assert.deepEqual(look.draftAfterConflict(sent, now, conflict), {
    revision: "r3",
    season: "valentines",
    gems: { "lapis": { hat: "party", eyes: "kawaii" } },
  });
  assert.deepEqual(look.draftAfterConflict(sent, sent, conflict), conflict);
});

// Clean-room review round 3, on 1cc114fd9: a successful save closed the editor even when a pick was made while
// it was in flight, so that pick was lost.
test("a pick made while a successful save is in flight keeps the editor open", () => {
  const sent: GemAppearance = { revision: "r1", season: "none", gems: { "lapis": { hat: "party" } } };
  const now: GemAppearance = { ...sent, gems: { "lapis": { hat: "party", eyes: "kawaii" } } };
  const saved: GemAppearance = { revision: "r2", season: "none", gems: { "lapis": { hat: "party" } } };
  assert.deepEqual(look.draftAfterSave(sent, now, saved), {
    revision: "r2",
    season: "none",
    gems: { "lapis": { hat: "party", eyes: "kawaii" } },
  });
  assert.equal(look.draftAfterSave(sent, sent, saved), null);
  // A save that cleared the stale revision on the way is not an edit.
  assert.equal(look.draftAfterSave(sent, { ...sent, revision: undefined }, saved), null);
});
