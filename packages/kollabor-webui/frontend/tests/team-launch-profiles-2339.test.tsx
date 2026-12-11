import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "vitest";
import { EngineApi } from "../src/api.ts";

const sheet = readFileSync(new URL("../src/components/agents/TeamLaunchSheet.tsx", import.meta.url), "utf8");
const sidebar = readFileSync(new URL("../src/components/shell/AppSidebar.tsx", import.meta.url), "utf8");
const modelPicker = readFileSync(new URL("../src/components/shell/ModelPicker.tsx", import.meta.url), "utf8");
const apiSource = readFileSync(new URL("../src/api.ts", import.meta.url), "utf8");

test("team launch Profile options come from loadouts and preserve saved values", () => {
  assert.match(sheet, /loadouts\.map\(/);
  assert.match(sheet, /entry\.name/);
  assert.match(sheet, /selectedMemberProfile\s*&&\s*!loadouts\.some\(\(entry\)\s*=>\s*entry\.name\s*===\s*selectedMemberProfile\)/);
  assert.match(sheet, /seat\.profile\s*\|\|\s*persona\.profile/);
});

test("single-agent launch Profile options come from loadouts", () => {
  assert.match(sidebar, /loadouts/);
  assert.match(modelPicker, /loadouts\.map\(/);
});

test("team rows show saved Profiles with an override for every member", () => {
  assert.match(sheet, /Agent Type/);
  assert.match(sheet, /Profile/);
  assert.match(sheet, /Folder/);
  assert.match(sheet, /seat\.profile\s*\|\|\s*persona\.profile/);
  assert.match(sheet, /memberProfiles/);
  assert.match(sheet, /setMemberProfiles/);
  assert.match(sheet, /TEAM_DEFAULT_PROFILE/);
});

test("the shared Profile applies to all member cells and changed values are sent", () => {
  assert.match(sheet, /memberProfiles\[name\]\s*=\s*value/);
  assert.match(sheet, /memberProfiles\[name\]\s*!==\s*savedProfile/);
  assert.match(sheet, /memberProfiles:\s*changedProfiles/);
  assert.match(apiSource, /memberProfiles\?: Record<string, string>/);
  assert.match(apiSource, /member_profiles/);
});

test("member folders stay disabled and explain the current folder behavior", () => {
  assert.match(sheet, /disabled[^\n]*Team Folder|Team Folder[^\n]*disabled/);
  assert.match(sheet, /Folder per member: Not built yet\. Every member starts in the Folder above\./);
});

test("phone controls use full width and coarse-pointer touch sizing", () => {
  assert.match(sheet, /sm:hidden/);
  assert.match(sheet, /pointer-coarse:[^"`]*min-h-11|pointer-coarse:min-h-11/);
  assert.match(sheet, /hidden[^"`]*sm:[^"`]*table-cell|hidden[^"`]*sm:block/);
});

test("launchTeam serializes per-member selections using the engine field name", async () => {
  const originalFetch = globalThis.fetch;
  let requestBody: Record<string, unknown> | null = null;
  globalThis.fetch = async (_input, init) => {
    requestBody = JSON.parse(String(init?.body)) as Record<string, unknown>;
    return new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  try {
    await new EngineApi("http://engine.test").launchTeam("crew", "/work", "", {
      memberProfiles: { lead: "Opus Max", writer: "Haiku Fast" },
    });
    assert.deepEqual(requestBody?.member_profiles, { lead: "Opus Max", writer: "Haiku Fast" });
  } finally {
    globalThis.fetch = originalFetch;
  }
});
