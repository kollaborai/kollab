import assert from "node:assert/strict";
import test from "node:test";
import { isGemAvatar, mascotActivityFor } from "../src/components/agents/avatar-model.ts";
import type { Activity } from "../src/components/gems/gem-face.ts";

const activities: Activity[] = [
  "idle", "thinking", "reading", "typing", "speaking", "searching", "messaging", "tasking",
  "error", "waiting", "dreaming", "dance", "booting", "offline",
];

test("mascot activity preserves every shared activity and explicit activity wins", () => {
  for (const activity of activities) {
    assert.equal(mascotActivityFor("idle", true, activity), activity);
    assert.equal(mascotActivityFor(activity.toUpperCase(), true), activity);
  }
});

test("mascot activity normalizes Gem statuses for the authored working fallback", () => {
  for (const state of ["working", "processing", "busy", "running", "streaming"]) {
    assert.equal(mascotActivityFor(state, true), "thinking", state);
  }
  assert.equal(mascotActivityFor("thinking", true), "thinking");
  assert.equal(mascotActivityFor("blocked", true), "waiting");
  assert.equal(mascotActivityFor("registered", true), "booting");
  assert.equal(mascotActivityFor("stopped", true), "offline");
  assert.equal(mascotActivityFor("available", true), "idle");
  assert.equal(mascotActivityFor(null, true), "idle");
});

test("offline presence overrides activity and state", () => {
  assert.equal(mascotActivityFor("speaking", false, "thinking"), "offline");
});

test("installed mascots remain non-Gem avatar identities", () => {
  assert.equal(isGemAvatar({ kind: "mascot", id: "local.clay-walker" }), false);
});
