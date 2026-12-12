import assert from "node:assert/strict";
import { test } from "vitest";
import { DEFAULT_CHOICE, launchProfileFields, profileChoice } from "../src/components/agents/LaunchAgentSheet.tsx";

test("a Profile named default launches on that Profile, not on the Default job (#2572)", () => {
  assert.notEqual(profileChoice("default"), DEFAULT_CHOICE);
  assert.deepEqual(launchProfileFields(profileChoice("default")), { profile: "default", use_default_profile: false });
});

test("the Default choice launches on the Default job (#2572)", () => {
  assert.deepEqual(launchProfileFields(DEFAULT_CHOICE), { profile: undefined, use_default_profile: true });
  assert.deepEqual(launchProfileFields(profileChoice("Opus Max")), { profile: "Opus Max", use_default_profile: false });
});
