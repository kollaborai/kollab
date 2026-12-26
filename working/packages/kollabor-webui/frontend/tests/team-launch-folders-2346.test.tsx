import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "vitest";
import { EngineApi } from "../src/api.ts";

const sheet = readFileSync(new URL("../src/components/agents/TeamLaunchSheet.tsx", import.meta.url), "utf8");

test("each member row defaults to the team folder", () => {
  assert.match(sheet, /Team Folder/);
  assert.match(sheet, /Folder for \$\{member\.persona\.display_name\}/);
  assert.match(sheet, /WorkspacePicker/);
});

test("launch sends only member folders that differ from the team folder", async () => {
  assert.match(sheet, /memberFolders/);
  assert.match(sheet, /memberFolders\[name\].*folder/);
  assert.match(sheet, /memberFolders:\s*changedFolders/);
  const originalFetch = globalThis.fetch;
  let requestBody: Record<string, unknown> | null = null;
  globalThis.fetch = async (_input, init) => {
    requestBody = JSON.parse(String(init?.body)) as Record<string, unknown>;
    return new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  try {
    await new EngineApi("http://engine.test").launchTeam("crew", "/team", "", {
      memberFolders: { writer: "/writer" },
    });
    assert.deepEqual(requestBody?.member_folders, { writer: "/writer" });
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("the sheet no longer calls member folders not built yet", () => {
  assert.doesNotMatch(sheet, /Folder per member: Not built yet/);
});

test("each member row has one folder picker sized like its Profile select", () => {
  const picker = readFileSync(new URL("../src/components/shell/WorkspacePicker.tsx", import.meta.url), "utf8");
  assert.equal(sheet.match(/id=\{`team-launch-member-folder-/g)?.length, 1);
  assert.match(sheet, /<WorkspacePicker\b[^>]*?id=\{`team-launch-member-folder-[^>]*?className="[^"]*\bmin-h-11\b/);
  assert.match(picker, /className=\{cn\([^)]*\bclassName\b/);
});

test("member folder labels use the basename for Windows paths", () => {
  assert.ok(sheet.includes(String.raw`memberFolders[name].split(/[\\/]/)`));
  const selected = String.raw`D:\Project\member-workspace`;
  assert.equal(selected.split(/[\\/]/).filter(Boolean).pop(), "member-workspace");
});
