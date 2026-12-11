import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "vitest";

test("team reporting tree does not repeat Lead as the lead member's role", async () => {
  const { teamRowRoleLabel } = await import("../src/components/agents/team-model.ts");
  assert.equal(typeof teamRowRoleLabel, "function");
  const lead = { member: { role: "Lead" }, lead: true };
  const planner = { member: { role: "Planner" }, lead: true };

  assert.equal(teamRowRoleLabel(lead, "Agent"), null);
  assert.equal(teamRowRoleLabel(planner, "Agent"), "Planner");
  assert.equal(teamRowRoleLabel({ member: { role: "" }, lead: false }, "Agent"), "Agent");
});

test("team launch header aligns its member count with the dialog close control", () => {
  const sheet = readFileSync(new URL("../src/components/agents/TeamLaunchSheet.tsx", import.meta.url), "utf8");
  assert.match(sheet, /className="flex shrink-0 items-center gap-2 px-5 pt-2 pointer-coarse:pt-1\.5 pointer-coarse:pr-12"/);
});
